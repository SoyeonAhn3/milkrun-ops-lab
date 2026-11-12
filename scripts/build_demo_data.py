"""원본 C101에서 데모 데이터를 만든다. 저장소 루트에서 `python -m scripts.build_demo_data`로 실행한다.

용량 후보마다 Baseline·개선 사례를 탐색해 비교표를 출력하고, 용량을 고른 뒤 data/demo/에 4개 파일을 쓴다.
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
from core.constraint_validator import RoutePlan, RouteSchedule, Violation, distance, validate_plan
from core.data_loader import (AddressCandidate, OperationRules, Supplier, load_address_candidates, load_rules,
                              parse_solomon, write_suppliers_csv)
from core.reassignment import MoveSupplier, Operation, apply_operations
from core.route_optimizer import RouteSolver

ROOT = Path(__file__).resolve().parents[1]


class CapacityNotFound(RuntimeError):
    pass


def _passed(result: CapacitySearch) -> bool:
    return result.baseline is not None and result.improvement is not None


def choose_capacity(results: Sequence[CapacitySearch], preferred: int) -> CapacitySearch:
    passing = [r for r in results if _passed(r)]
    if not passing:
        if any(r.arcs_no_solution > 0 for r in results):
            raise CapacityNotFound("미확정: 통과한 용량이 없지만 OR-Tools가 해를 못 찾은 조각이 있어 불가능이 입증되지 않았다")
        raise CapacityNotFound("없음: 모든 용량 후보에서 조건을 만족하는 Baseline·개선 사례가 없다")
    return min(passing, key=lambda r: (abs(r.capacity - preferred), r.capacity))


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
    """S2(Capa 위험 노선 업체를 이웃 노선으로 이동)와 S3(그 업체 물량 +30%)를 한 번 실행한 결과 한 줄씩."""
    capacity, routes = result.capacity, result.baseline.routes
    loads = [sum(suppliers[s].base_demand for s in r.supplier_ids) for r in routes]
    k = next(i for i, load in enumerate(loads) if load_band(utilization_pct(load, capacity), rules) == "CAPACITY_RISK")
    risk = routes[k]
    neighbors = [routes[i] for i in (k - 1, k + 1) if 0 <= i < len(routes)]
    _, sid, target = min(
        (distance((suppliers[a].x, suppliers[a].y), (suppliers[b].x, suppliers[b].y)), a, n.route_id)
        for n in neighbors for a in sorted(risk.supplier_ids) for b in sorted(n.supplier_ids))

    replay = apply_operations(routes, [MoveSupplier(sid, risk.route_id, target)], RouteSolver(suppliers, capacity, rules))
    s2 = f"S2 업체 이동 {sid} {risk.route_id}→{target}: "
    if replay.passed:
        s2 += (f"검증 통과, 예상 총비용 {result.baseline.cost:.2f} → "
               f"{plan_cost(replay.check.schedules.values(), rules):.2f}")
    elif replay.check is None:
        s2 += "해 확보 실패 — " + ", ".join(f"{rid} {r.status} ({r.detail})" for rid, r in replay.route_results.items()
                                       if r.status != "FOUND")
    else:
        s2 += "검증 실패 — " + ", ".join(f"{v.code} {v.route_id} {v.supplier_id}" for v in replay.check.violations)

    old = suppliers[sid].base_demand
    new = round(old * 1.3)
    changed = {**suppliers, sid: dataclasses.replace(suppliers[sid], base_demand=new)}
    solved = RouteSolver(changed, capacity, rules).solve(risk.supplier_ids)
    s3 = f"S3 물량 +30% {sid} {old}→{new} ({risk.route_id}): {solved.status}" + (f" — {solved.detail}" if solved.detail else "")
    return [s2, s3]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows 기본 cp949로는 출력 문자 일부를 쓸 수 없다
    _, raw = parse_solomon(ROOT / "data/raw/c101.txt")
    suppliers = {s.supplier_id: s for s in raw}
    rules = load_rules(ROOT / "data/config/operational_rules.json")
    candidates = load_address_candidates(ROOT / "data/config/virtual_addresses.json")

    results = []
    for capacity in rules.capacity_candidates:
        print(f"용량 {capacity} 탐색 중...", flush=True)
        results.append(search_capacity(suppliers, capacity, rules))
    print(capacity_table(results, suppliers))

    chosen = choose_capacity(results, rules.preferred_capacity)
    print(f"\n선택 용량: {chosen.capacity}")
    addresses = assign_addresses(chosen.baseline.routes, dict(angular_order(suppliers, rules)), candidates)
    addressed = addressed_suppliers(suppliers, chosen.baseline.routes, addresses)
    write_demo_files(chosen, addressed, rules, ROOT / "data/demo")

    print("\n시나리오:")
    for line in describe_scenarios(chosen, addressed, rules):
        print(f"- {line}")
    print("\n노선별 가상 배치 주소:")
    for route in chosen.baseline.routes:
        a = addresses[route.route_id]
        print(f"- {route.route_id}: {a.sido} {a.sigungu} ({a.bearing_deg}°), 업체 {', '.join(route.supplier_ids)}")


if __name__ == "__main__":
    main()
