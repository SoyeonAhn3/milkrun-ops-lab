"""시뮬레이션 Draft: Baseline + 조작 목록 + revision + 마지막 실행 결과.

현재안은 매번 Baseline에서 조작 목록을 처음부터 재생해 만든다. 그래서 Undo는 마지막 조작을 빼는 것, 초기화는
목록을 비우는 것이고, 재계산 노선은 "Baseline 이후 손댄 모든 노선"이라 누락이 없다. 같은 입력의 노선은 솔버
캐시가 다시 쓴다. 조작·Undo·초기화는 모두 revision을 올리고, 실행 결과는 만든 revision과 같을 때만 현재안의
상태가 된다.
"""
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping, Sequence

import pandas as pd

from core.analytics import BaselineReport, baseline_report, load_band, plan_kpis, utilization_pct
from core.constraint_validator import RoutePlan, distance
from core.data_loader import OperationRules, Supplier, load_suppliers_csv, read_json
from core.reassignment import (ChangeDemand, MoveSupplier, Operation, ReplayResult, apply_operations, assign,
                               operation_from_json)
from core.route_optimizer import RouteSolver

PRESETS = ("S1", "S2", "S3")


@dataclass(frozen=True)
class SimulationBase:
    """바꾸지 않는 입력: 고정 Baseline 계획·업체·용량·규칙과 Baseline KPI, 캐시를 가진 솔버.

    화면은 이것을 서버 캐시에 두고, 앱이 켜진 채 코드가 바뀌면 Streamlit은 모듈만 다시 읽고 캐시는 남긴다.
    그래서 isinstance로 종류를 가르는 조작(Operation)은 여기에 두지 않는다(예시 사례는 preset_operations가 그때 만든다).
    """
    routes: tuple[RoutePlan, ...]
    suppliers: dict[str, Supplier]
    capacity: int
    rules: OperationRules
    demo_dir: Path
    baseline: BaselineReport
    solver: RouteSolver


def load_simulation_base(demo_dir: Path, rules: OperationRules) -> SimulationBase:
    stored = read_json(demo_dir / "baseline_routes.json")
    routes = tuple(RoutePlan(r["route_id"], r["vehicle_id"], tuple(s["supplier_id"] for s in r["stops"]), r["active"])
                   for r in stored["routes"])
    suppliers = load_suppliers_csv(demo_dir / "suppliers.csv")
    capacity = stored["capacity"]
    return SimulationBase(routes, suppliers, capacity, rules, demo_dir, baseline_report(demo_dir, rules),
                          RouteSolver(suppliers, capacity, rules))


@dataclass(frozen=True)
class RunResult:
    input_revision: int
    status: str  # VALIDATED / INVALID / NO_SOLUTION_FOUND / INFEASIBLE / ERROR
    replay: ReplayResult
    kpis: tuple[pd.DataFrame, pd.DataFrame, dict] | None  # (노선별, 방문별, 전체). 해 없는 노선이 있으면 None


def decide_status(replay: ReplayResult) -> str:
    """손댄 노선의 계산 결과가 먼저: 오류 → 불가능 → 해 미발견. 모두 해를 찾았으면 전체 검증으로 정한다."""
    statuses = {r.status for r in replay.route_results.values()}
    for status in ("ERROR", "INFEASIBLE", "NO_SOLUTION_FOUND"):
        if status in statuses:
            return status
    return "VALIDATED" if replay.check.passed else "INVALID"


@dataclass(frozen=True)
class Draft:
    operations: tuple[Operation, ...] = ()
    revision: int = 0
    result: RunResult | None = None

    def add(self, op: Operation, base: SimulationBase) -> "Draft":
        operations = self.operations + (op,)
        assign(base.routes, operations, base.suppliers)  # 적용할 수 없는 조작이면 ValueError
        return replace(self, operations=operations, revision=self.revision + 1)

    def undo(self) -> "Draft":
        if not self.operations:
            raise ValueError("no operation to undo")
        return replace(self, operations=self.operations[:-1], revision=self.revision + 1)

    def reset(self) -> "Draft":
        return replace(self, operations=(), revision=self.revision + 1)

    def run(self, base: SimulationBase) -> "Draft":
        replay = apply_operations(base.routes, self.operations, base.solver)
        kpis = None
        if replay.check is not None:
            kpis = plan_kpis(replay.routes, replay.check.schedules, replay.suppliers, base.demo_dir, base.rules)
        return replace(self, result=RunResult(self.revision, decide_status(replay), replay, kpis))

    @property
    def status(self) -> str:
        if self.result is not None and self.result.input_revision == self.revision:
            return self.result.status
        return "DRAFT"

    @property
    def can_save(self) -> bool:
        return self.status == "VALIDATED"


@dataclass(frozen=True)
class Comparison:
    same_demand: bool  # 업체별 실제 물량이 모두 같음(총량만 같으면 다름)
    demand_changes: tuple[tuple[str, int, int], ...]  # (업체, Baseline 물량, 현재안 물량)
    before: dict  # Baseline PLAN_KPIS_SQL 행
    after: dict  # 현재안 PLAN_KPIS_SQL 행

    def diff(self, key: str) -> float:
        """현재안 − Baseline(PLAN_KPIS_SQL 열)."""
        return self.after[key] - self.before[key]

    @property
    def cost_diff(self) -> float:
        return self.diff("total_cost")

    @property
    def cost_pct(self) -> float:
        return self.cost_diff * 100 / self.before["total_cost"]


def demand_changes(base: SimulationBase, suppliers: Mapping[str, Supplier]) -> tuple[tuple[str, int, int], ...]:
    """(업체, Baseline 물량, 현재안 물량), 업체 ID 순. 경로 KPI가 없는 결과에도 쓴다."""
    return tuple((sid, base.suppliers[sid].base_demand, s.base_demand) for sid, s in sorted(suppliers.items())
                 if s.base_demand != base.suppliers[sid].base_demand)


def compare(base: SimulationBase, result: RunResult) -> Comparison:
    if result.kpis is None:
        raise ValueError(f"no route KPIs for status {result.status}")
    changes = demand_changes(base, result.replay.suppliers)
    return Comparison(not changes, changes, base.baseline.plan, result.kpis[2])


@dataclass(frozen=True)
class RouteDelta:
    """손댄 노선 하나의 (Baseline, 현재안). 운행 제외면 현재안 값은 0이고 비율은 None."""
    route_id: str
    active: bool
    distance: tuple[float, float]
    duration: tuple[float, float]
    return_time: tuple[float, float]
    utilization: tuple[float, float]
    distance_ratio: float | None
    duration_ratio: float | None
    detour: bool  # 거리나 운행 시간이 rules.detour_alert_ratio 배 이상


def route_deltas(base: SimulationBase, result: RunResult) -> list[RouteDelta]:
    """손댄 노선(배정·순서·운행 여부가 Baseline과 다르거나 다시 계산한 노선, 물량만 바꾼 노선 포함)만, 노선 ID 순."""
    if result.kpis is None:
        raise ValueError(f"no route KPIs for status {result.status}")
    before_plans = {r.route_id: r for r in base.routes}
    before = base.baseline.routes.set_index("route_id")
    after = result.kpis[0].set_index("route_id")
    deltas = []
    for plan in result.replay.routes:
        if plan == before_plans[plan.route_id] and plan.route_id not in result.replay.route_results:
            continue
        b = before.loc[plan.route_id]
        if not plan.active:
            deltas.append(RouteDelta(plan.route_id, False, (b.distance, 0.0), (b.duration, 0.0),
                                     (b.return_time, 0.0), (b.utilization_pct, 0.0), None, None, False))
            continue
        a = after.loc[plan.route_id]
        distance_ratio, duration_ratio = a.distance / b.distance, a.duration / b.duration
        deltas.append(RouteDelta(
            plan.route_id, True, (b.distance, a.distance), (b.duration, a.duration), (b.return_time, a.return_time),
            (b.utilization_pct, a.utilization_pct), distance_ratio, duration_ratio,
            max(distance_ratio, duration_ratio) >= base.rules.detour_alert_ratio))
    return sorted(deltas, key=lambda d: d.route_id)


ROUTE_RISKS = ("CAPACITY_RISK", "UNDERLOADED", "DEADLINE_ALERT")


def route_risks(routes: pd.DataFrame) -> set[tuple[str, str]]:
    """ROUTE_KPIS_SQL 행에서 (노선, 위험). 운영 현황 위험 카드와 같은 규칙."""
    risks = {(r.route_id, r.load_band) for r in routes.itertuples() if r.load_band in ROUTE_RISKS}
    return risks | {(r.route_id, "DEADLINE_ALERT") for r in routes.itertuples() if r.deadline_alert}


def risk_changes(base: SimulationBase, result: RunResult) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(해소된 위험, 새로 생긴 위험). 운행 제외한 노선의 위험은 해소로 센다."""
    if result.kpis is None:
        raise ValueError(f"no route KPIs for status {result.status}")
    before, after = route_risks(base.baseline.routes), route_risks(result.kpis[0])
    return sorted(before - after), sorted(after - before)


def nearest_supplier(base: SimulationBase, supplier_id: str, route: RoutePlan) -> tuple[str | None, float]:
    """실행 전 가늠값: 대상 노선 업체 중 가장 가까운 업체와 거리. 노선에 업체가 없으면 (None, FC까지 거리)."""
    s = base.suppliers[supplier_id]
    if not route.supplier_ids:
        return None, distance((s.x, s.y), (base.rules.fc_x, base.rules.fc_y))
    d, sid = min((distance((s.x, s.y), (base.suppliers[o].x, base.suppliers[o].y)), o) for o in route.supplier_ids)
    return sid, d


def moved_suppliers(before: Sequence[RoutePlan], after: Sequence[RoutePlan]) -> list[tuple[str, str, str]]:
    """(업체, 이전 노선, 새 노선). 옮겼다가 되돌린 업체는 없다."""
    old = {sid: r.route_id for r in before for sid in r.supplier_ids}
    new = {sid: r.route_id for r in after for sid in r.supplier_ids}
    return [(sid, old[sid], new[sid]) for sid in sorted(new) if old.get(sid) != new[sid]]


class ScenarioNotFound(RuntimeError):
    """예시 사례 S2(해 미발견)·S3(불가능 입증)에 맞는 조작이 없다. 조건을 완화하지 않고 멈춘다."""


@dataclass(frozen=True)
class ScenarioTargets:
    move: MoveSupplier  # S2: 업체 이동 하나로 해 미발견
    demand: ChangeDemand  # S3: 물량 +30% 하나로 용량 초과(불가능 입증)


def scenario_targets(routes: Sequence[RoutePlan], solver: RouteSolver) -> ScenarioTargets:
    """S2·S3 대상. Capa 위험 노선의 업체를 다른 모든 운행 노선으로 옮기는 후보를
    (대상 노선 업체까지 가장 가까운 거리, 업체, 출발, 대상) 순으로 시험해 처음 NO_SOLUTION_FOUND가 나는 이동이 S2.
    같은 후보 순서에서 처음 나오는 업체 중 물량 +30%(round(물량 × 1.3))가 그 노선 용량을 넘는 업체가 S3."""
    sup, cap, rules = solver.suppliers, solver.capacity, solver.rules
    load = {r.route_id: sum(sup[s].base_demand for s in r.supplier_ids) for r in routes}
    risky = [r for r in routes if load_band(utilization_pct(load[r.route_id], cap), rules) == "CAPACITY_RISK"]

    def xy(sid: str) -> tuple[float, float]:
        return sup[sid].x, sup[sid].y

    candidates = sorted((min(distance(xy(a), xy(b)) for b in o.supplier_ids), a, r.route_id, o.route_id)
                        for r in risky for a in r.supplier_ids for o in routes
                        if o.route_id != r.route_id and o.active and o.supplier_ids)
    move = None
    for _, a, src, dst in candidates:
        replay = apply_operations(routes, [MoveSupplier(a, src, dst)], solver)
        status = decide_status(replay)
        if status == "ERROR":
            # 솔버 오류는 "해 미발견"으로 세거나 건너뛰지 않고 멈춘다(건너뛰면 S2 대상이 조용히 바뀐다)
            raise RuntimeError(f"route solver error on {a} {src}→{dst}: "
                               + ", ".join(r.detail for r in replay.route_results.values() if r.status == "ERROR"))
        if status == "NO_SOLUTION_FOUND":
            move = MoveSupplier(a, src, dst)
            break
    demand = next((ChangeDemand(a, round(sup[a].base_demand * 1.3))
                   for a, src in dict.fromkeys((a, src) for _, a, src, _ in candidates)
                   if load[src] - sup[a].base_demand + round(sup[a].base_demand * 1.3) > cap), None)
    if move is None or demand is None:
        raise ScenarioNotFound(f"S2 {move}, S3 {demand}: 조건에 맞는 조작이 없다")
    return ScenarioTargets(move, demand)


def preset_operations(name: str, base: SimulationBase) -> tuple[Operation, ...]:
    """예시 사례 S1(고정 개선 사례)·S2(해 미발견)·S3(불가능 입증)의 조작. 부를 때마다 지금 코드의 조작으로 만든다."""
    if name == "S1":
        return tuple(operation_from_json(o) for o in read_json(base.demo_dir / "known_improvement.json")["operations"])
    targets = scenario_targets(base.routes, base.solver)
    return {"S2": (targets.move,), "S3": (targets.demand,)}[name]


def start_from(operations: Sequence[Operation], base: SimulationBase, draft: Draft) -> Draft:
    """지금 Draft를 버리고 Baseline에서 조작을 하나씩 이력에 넣은 뒤 실행한다(예시 사례·저장안 다시 편집).

    draft.reset() 대신 지금 코드의 Draft로 새로 시작한다. 코드가 바뀐 뒤 세션에 남은 Draft는 예전 코드의 것이라
    그 메서드가 새 조작을 예전 isinstance 판정으로 처리하기 때문이다.
    """
    draft = Draft(revision=draft.revision + 1)
    for op in operations:
        draft = draft.add(op, base)
    return draft.run(base)


def apply_preset(name: str, base: SimulationBase, draft: Draft) -> Draft:
    return start_from(preset_operations(name, base), base, draft)
