"""원본 C101에서 데모 데이터를 만든다. 저장소 루트에서 `python -m scripts.build_demo_data`로 실행한다.

용량 후보마다 시도별로 Baseline·개선 사례를 탐색해 비교표를 출력하고, 모든 시도가 통과한 용량을 고른 뒤 data/demo/<시도 key>/에 4개 파일씩 쓴다.
어떤 용량도 통과하지 못하면 CapacityNotFound로 멈춘다(제약을 완화하지 않는다).
"""
import csv
import dataclasses
import json
import sys
from pathlib import Path
from typing import Mapping, Sequence

from core.analytics import load_band, overall_utilization_pct, plan_cost, route_cost, utilization_pct
from core.baseline_generator import CapacitySearch, angular_order, assign_addresses, search_capacity
from core.constraint_validator import RoutePlan, RouteSchedule, Violation, validate_plan
from core.data_loader import (AddressCandidate, OperationRules, Supplier, load_rules, load_sidos, parse_solomon,
                              sido_suppliers, write_suppliers_csv)
from core.reassignment import MoveSupplier, Operation, apply_operations
from core.route_optimizer import RouteSolver
from core.simulation import decide_status, scenario_targets

ROOT = Path(__file__).resolve().parents[1]


class CapacityNotFound(RuntimeError):
    pass


def _passed(result: CapacitySearch) -> bool:
    return result.baseline is not None and result.improvement is not None


def choose_capacity(results: Mapping[str, Sequence[CapacitySearch]], preferred: int) -> int:
    """시도 key → 용량 후보 순 탐색 결과. 모든 시도가 통과한 용량 중 preferred에 가장 가까운 값(같으면 작은 값)."""
    passing = [r.capacity for r in next(iter(results.values()))
               if all(_passed(s) for rs in results.values() for s in rs if s.capacity == r.capacity)]
    if not passing:
        if any(r.arcs_no_solution > 0 for rs in results.values() for r in rs):
            raise CapacityNotFound("미확정: 통과한 용량이 없지만 OR-Tools가 해를 못 찾은 조각이 있어 불가능이 입증되지 않았다")
        raise CapacityNotFound("없음: 모든 용량 후보에서 조건을 만족하는 Baseline·개선 사례가 없다")
    return min(passing, key=lambda c: (abs(c - preferred), c))


def capacity_table(results: Sequence[CapacitySearch], suppliers: Mapping[str, Supplier]) -> str:
    lines = ["| 용량 | 풀어 둔 조각 | 해 없음 조각 | 위험 패턴 후보 | 통과 후보 | 선택 Baseline 노선별 적재율(%) | 절감액 | 절감률 |",
             "|---|---|---|---|---|---|---|---|"]
    for r in results:
        if _passed(r):
            utils = " · ".join(
                f"{utilization_pct(sum(suppliers[s].base_demand for s in p.supplier_ids), r.capacity):.0f}"
                for p in r.baseline.routes)
            saving = r.improvement.cost_before - r.improvement.cost_after
            tail = f"{utils} | {saving:.2f} | {saving * 100 / r.improvement.cost_before:.1f}%"
        else:
            tail = "- | - | -"
        lines.append(f"| {r.capacity} | {r.arcs_solved} | {r.arcs_no_solution} | {r.risk_mix_candidates} "
                     f"| {r.passing_candidates} | {tail} |")
    return "\n".join(lines)


def addressed_suppliers(suppliers: Mapping[str, Supplier], routes: Sequence[RoutePlan],
                        addresses: Mapping[str, AddressCandidate]) -> dict[str, Supplier]:
    """Baseline 노선의 가상 주소를 그 노선 업체마다 붙인다."""
    out = dict(suppliers)
    for route in routes:
        a = addresses[route.route_id]
        for sid in route.supplier_ids:
            out[sid] = dataclasses.replace(suppliers[sid], sido=a.sido, sigungu=a.sigungu)
    return out


def _round(x: float) -> float:
    return round(x, 4)


def _route_json(plan: RoutePlan, schedule: RouteSchedule | None, capacity: int, rules: OperationRules) -> dict:
    head = {"route_id": plan.route_id, "vehicle_id": plan.vehicle_id, "active": plan.active}
    if not plan.active:
        return {**head, "stops": []}
    util = utilization_pct(schedule.total_load, capacity)
    return {
        **head,
        "stops": [{"seq": k, "supplier_id": st.supplier_id, "arrival": _round(st.arrival),
                   "service_start": _round(st.service_start), "departure": _round(st.departure),
                   "load_after_pickup": st.load_after_pickup} for k, st in enumerate(schedule.stops, start=1)],
        "total_load": schedule.total_load,
        "utilization_pct": _round(util),
        "load_band": load_band(util, rules),
        "distance": _round(schedule.distance),
        "return_time": _round(schedule.return_time),
        "route_cost": _round(route_cost(schedule, rules)),
    }


def _kpi(schedules: Sequence[RouteSchedule], capacity: int, rules: OperationRules) -> dict:
    return {"vehicles_used": len(schedules),
            "total_distance": _round(sum(s.distance for s in schedules)),
            "total_cost_points": _round(plan_cost(schedules, rules)),
            "overall_utilization_pct": _round(overall_utilization_pct(schedules, capacity))}


def _violations_json(violations: Sequence[Violation]) -> list[dict]:
    return [dataclasses.asdict(v) for v in violations]


def _operation_json(op: Operation) -> dict:
    if isinstance(op, MoveSupplier):
        return {"type": "move_supplier", "supplier_id": op.supplier_id,
                "from_route": op.from_route, "to_route": op.to_route}
    return {"type": "deactivate_route", "route_id": op.route_id}


def _write_json(obj: dict, path: Path) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_demo_files(result: CapacitySearch, suppliers: Mapping[str, Supplier], rules: OperationRules,
                     out_dir: Path) -> None:
    capacity, routes, improvement = result.capacity, result.baseline.routes, result.improvement
    versions = {"constraints_version": rules.constraints_version, "cost_model_version": rules.cost_model_version,
                "capacity": capacity}
    out_dir.mkdir(parents=True, exist_ok=True)

    write_suppliers_csv([suppliers[sid] for sid in sorted(suppliers)], out_dir / "suppliers.csv")
    with (out_dir / "vehicles.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["vehicle_id", "route_id", "capacity", "fixed_cost", "cost_per_distance"])
        writer.writerows([r.vehicle_id, r.route_id, capacity, rules.fixed_cost, rules.cost_per_distance]
                         for r in routes)

    before = validate_plan(routes, suppliers, capacity, rules)
    before_schedules = [before.schedules[r.route_id] for r in routes]
    _write_json({
        "baseline_version": rules.baseline_version, **versions,
        "routes": [_route_json(r, before.schedules[r.route_id], capacity, rules) for r in routes],
        **_kpi(before_schedules, capacity, rules),
        "validation": {"passed": before.passed, "violations": _violations_json(before.violations)},
    }, out_dir / "baseline_routes.json")

    after = improvement.replay.check
    saving = improvement.cost_before - improvement.cost_after
    _write_json({
        "base_version": rules.baseline_version, **versions,
        "comparison": {"same_supplier_demand": True, "same_constraints": True, "same_cost_model": True},
        "operations": [_operation_json(op) for op in improvement.operations],
        "before_kpi": _kpi(before_schedules, capacity, rules),
        "after_kpi": _kpi(list(after.schedules.values()), capacity, rules),
        "after_routes": [_route_json(r, after.schedules.get(r.route_id), capacity, rules)
                         for r in improvement.replay.routes],
        "saving_points": _round(saving),
        "saving_pct": _round(saving * 100 / improvement.cost_before),
        "validation": {"before_passed": before.passed, "after_passed": after.passed,
                       "after_violations": _violations_json(after.violations)},
    }, out_dir / "known_improvement.json")


def describe_scenarios(result: CapacitySearch, suppliers: Mapping[str, Supplier], rules: OperationRules) -> list[str]:
    """예시 사례 S2(업체 이동 하나)와 S3(물량 +30% 하나)를 한 번 실행한 상태 한 줄씩. 대상은 화면과 같은 규칙."""
    routes = result.baseline.routes
    solver = RouteSolver(suppliers, result.capacity, rules)
    targets = scenario_targets(routes, solver)
    move, demand = targets.move, targets.demand
    demand_route = next(r.route_id for r in routes if demand.supplier_id in r.supplier_ids)
    s2 = decide_status(apply_operations(routes, [move], solver))
    s3 = decide_status(apply_operations(routes, [demand], solver))
    return [f"S2 업체 이동 {move.supplier_id} {move.from_route}→{move.to_route}: {s2}",
            f"S3 물량 +30% {demand.supplier_id} {suppliers[demand.supplier_id].base_demand}→{demand.new_demand} "
            f"({demand_route}): {s3}"]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows 기본 cp949로는 출력 문자 일부를 쓸 수 없다
    _, raw = parse_solomon(ROOT / "data/raw/c101.txt")
    raw = {s.supplier_id: s for s in raw}
    rules = load_rules(ROOT / "data/config/operational_rules.json")
    sidos = load_sidos(ROOT / "data/config/sido.json")
    suppliers = {sido.key: sido_suppliers(raw, sido) for sido in sidos}

    results = {}
    for sido in sidos:
        results[sido.key] = []
        for capacity in rules.capacity_candidates:
            print(f"{sido.name} 용량 {capacity} 탐색 중...", flush=True)
            results[sido.key].append(search_capacity(suppliers[sido.key], capacity, rules, sido.first_route_no))
        print(f"\n## {sido.name}\n{capacity_table(results[sido.key], suppliers[sido.key])}\n")

    capacity = choose_capacity(results, rules.preferred_capacity)
    print(f"선택 용량: {capacity}")
    # 모든 시도의 예시 사례 S2·S3 대상을 먼저 확인한다. 하나라도 없으면(ScenarioNotFound) 아무 파일도 쓰지 않고 멈춘다
    prepared = []
    for sido in sidos:
        chosen = next(r for r in results[sido.key] if r.capacity == capacity)
        addresses = assign_addresses(chosen.baseline.routes, dict(angular_order(suppliers[sido.key], rules)),
                                     sido.candidates)
        addressed = addressed_suppliers(suppliers[sido.key], chosen.baseline.routes, addresses)
        prepared.append((sido, chosen, addresses, addressed, describe_scenarios(chosen, addressed, rules)))

    for sido, chosen, addresses, addressed, scenarios in prepared:
        out_dir = ROOT / "data/demo" / sido.key
        out_dir.mkdir(parents=True, exist_ok=True)
        write_demo_files(chosen, addressed, rules, out_dir)

        print(f"\n## {sido.name} (FC {sido.fc_sigungu})\n시나리오:")
        for line in scenarios:
            print(f"- {line}")
        print("노선별 가상 배치 주소:")
        for route in chosen.baseline.routes:
            a = addresses[route.route_id]
            print(f"- {route.route_id}: {a.sido} {a.sigungu} ({a.bearing_deg}°), 업체 {', '.join(route.supplier_ids)}")


if __name__ == "__main__":
    main()
