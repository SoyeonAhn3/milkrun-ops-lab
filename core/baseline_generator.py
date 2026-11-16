"""부채꼴 6노선 Baseline 전수 탐색, 저적재 노선 제거 개선 사례 탐색, 노선별 가상 배치 주소.

업체를 FC 기준 각도 순으로 한 줄로 세우고 이어진 조각 6개로 자르는 모든 경우를 시험한다.
결과는 실행 시점과 무관하게 항상 같다(업체 집합은 정렬해서 순회, 솔버는 시간제한 없음).
"""
import itertools
import math
from dataclasses import dataclass
from typing import Mapping, Sequence

from core.analytics import load_band, plan_cost, route_cost, utilization_pct
from core.constraint_validator import RoutePlan, reconstruct_route
from core.data_loader import AddressCandidate, OperationRules, Supplier
from core.reassignment import DeactivateRoute, MoveSupplier, Operation, ReplayResult, apply_operations
from core.route_optimizer import RouteSolver

BASELINE_ROUTE_COUNT = 6


@dataclass(frozen=True)
class BaselineCandidate:
    cuts: tuple[int, ...]
    routes: tuple[RoutePlan, ...]
    cost: float


@dataclass(frozen=True)
class Improvement:
    removed_route: str
    operations: tuple[Operation, ...]
    replay: ReplayResult
    cost_before: float
    cost_after: float


@dataclass(frozen=True)
class CapacitySearch:
    capacity: int
    arcs_solved: int
    arcs_no_solution: int
    risk_mix_candidates: int
    passing_candidates: int
    baseline: BaselineCandidate | None
    improvement: Improvement | None


def angular_order(suppliers: Mapping[str, Supplier], rules: OperationRules) -> list[tuple[str, float]]:
    def key(s: Supplier) -> tuple[float, float, str]:
        dx, dy = s.x - rules.fc_x, s.y - rules.fc_y
        return math.degrees(math.atan2(dy, dx)), math.hypot(dx, dy), s.supplier_id

    ordered = [(k[2], k[0]) for k in sorted(key(s) for s in suppliers.values())]
    angles = [a for _, a in ordered]
    # 원형으로 본 빈틈. gaps[i]는 i번째 업체 바로 앞의 빈틈이고, 가장 큰 빈틈 바로 뒤에서 시작한다
    gaps = [angles[0] + 360 - angles[-1]] + [angles[i] - angles[i - 1] for i in range(1, len(angles))]
    start = gaps.index(max(gaps))
    rotated = ordered[start:] + ordered[:start]
    unwrapped, offset = [], 0.0
    for k, (sid, angle) in enumerate(rotated):
        if k and angle + offset < unwrapped[-1][1]:
            offset += 360
        unwrapped.append((sid, angle + offset))
    return unwrapped


def _route_cost_of(sequence: Sequence[str], solver: RouteSolver) -> float:
    return route_cost(reconstruct_route("", sequence, solver.suppliers, solver.rules), solver.rules)


def find_improvement(candidate: BaselineCandidate, solver: RouteSolver) -> Improvement | None:
    """저적재 노선 하나를 없애고 그 업체를 남은 노선에 나누는 모든 경우 중 절감액이 가장 큰 것."""
    rules, capacity, suppliers = solver.rules, solver.capacity, solver.suppliers
    members = {r.route_id: frozenset(r.supplier_ids) for r in candidate.routes}
    demand = {rid: sum(suppliers[sid].base_demand for sid in ids) for rid, ids in members.items()}
    base_cost = {r.route_id: _route_cost_of(r.supplier_ids, solver) for r in candidate.routes}
    merged_cost: dict[frozenset[str], float | None] = {}  # 업체 집합 → 노선 비용, 해가 없으면 None

    def cost_of(ids: frozenset[str]) -> float | None:
        if ids not in merged_cost:
            result = solver.solve(ids)
            if result.status == "ERROR":
                raise RuntimeError(f"route solver error on {sorted(ids)}: {result.detail}")
            merged_cost[ids] = _route_cost_of(result.sequence, solver) if result.status == "FOUND" else None
        return merged_cost[ids]

    best = None
    for removed in sorted(members):
        if load_band(utilization_pct(demand[removed], capacity), rules) != "UNDERLOADED":
            continue
        movers = sorted(members[removed])
        others = sorted(rid for rid in members if rid != removed)
        for targets in itertools.product(others, repeat=len(movers)):
            added = {rid: frozenset(sid for sid, t in zip(movers, targets) if t == rid) for rid in set(targets)}
            if any(demand[rid] + sum(suppliers[sid].base_demand for sid in ids) > capacity
                   for rid, ids in added.items()):
                continue
            new_costs = {rid: cost_of(members[rid] | ids) for rid, ids in added.items()}
            if any(c is None for c in new_costs.values()):
                continue
            cost = sum(new_costs.get(rid, base_cost[rid]) for rid in others)
            if cost < candidate.cost - 1e-9:
                key = (-(candidate.cost - cost), removed, targets)
                if best is None or key < best[0]:
                    best = (key, removed, movers, targets)
    if best is None:
        return None

    _, removed, movers, targets = best
    operations = tuple(MoveSupplier(sid, removed, t) for sid, t in zip(movers, targets)) + (DeactivateRoute(removed),)
    replay = apply_operations(candidate.routes, operations, solver)
    if not replay.passed:
        raise RuntimeError(f"improvement found in search failed on replay: {operations!r}")
    return Improvement(removed, operations, replay, candidate.cost, plan_cost(replay.check.schedules.values(), rules))


def search_capacity(suppliers: Mapping[str, Supplier], capacity: int, rules: OperationRules,
                    first_route_no: int = 1) -> CapacitySearch:
    """노선·차량 번호는 first_route_no부터 부채꼴 각도 순(R{n:02d}, V{n:02d})."""
    solver = RouteSolver(suppliers, capacity, rules)
    ids = [sid for sid, _ in angular_order(suppliers, rules)]
    n = len(ids)

    # 이어진 업체 조각(업체 3곳 이상, 수요 합 ≤ 용량)마다 한 번씩 풀어 둔다
    arcs = {}
    arcs_no_solution = 0
    for i in range(n):
        for j in range(i + rules.min_suppliers_per_route, n + 1):
            if sum(suppliers[sid].base_demand for sid in ids[i:j]) > capacity:
                continue
            result = solver.solve(ids[i:j])
            if result.status == "ERROR":
                # 모델 버그나 OR-Tools 예외는 "해 없음"으로 세지 않고 멈춘다
                raise RuntimeError(f"route solver error on {ids[i:j]}: {result.detail}")
            if result.status != "FOUND":
                arcs_no_solution += 1
                continue
            schedule = reconstruct_route("", result.sequence, suppliers, rules)
            arcs[(i, j)] = (result.sequence, route_cost(schedule, rules),
                            load_band(utilization_pct(schedule.total_load, capacity), rules))
    arcs_solved = len(arcs) + arcs_no_solution

    candidates = []
    for cuts in itertools.combinations(range(1, n), BASELINE_ROUTE_COUNT - 1):
        bounds = (0,) + cuts + (n,)
        pieces = [arcs.get((bounds[k], bounds[k + 1])) for k in range(BASELINE_ROUTE_COUNT)]
        if any(p is None for p in pieces):
            continue
        if {p[2] for p in pieces} != {"UNDERLOADED", "NORMAL", "CAPACITY_RISK"}:
            continue
        routes = tuple(RoutePlan(f"R{n:02d}", f"V{n:02d}", p[0]) for n, p in enumerate(pieces, first_route_no))
        candidates.append(BaselineCandidate(cuts, routes, sum(p[1] for p in pieces)))
    candidates.sort(key=lambda c: (c.cost, c.cuts))

    passing = []
    for candidate in candidates:
        improvement = find_improvement(candidate, solver)
        if improvement is not None:
            passing.append((candidate, improvement))
    baseline, improvement = passing[0] if passing else (None, None)
    return CapacitySearch(capacity, arcs_solved, arcs_no_solution, len(candidates), len(passing),
                          baseline, improvement)


def assign_addresses(routes: Sequence[RoutePlan], angles: Mapping[str, float],
                     candidates: Sequence[AddressCandidate]) -> dict[str, AddressCandidate]:
    """노선 부채꼴의 가운데 각도에 방향이 가장 가까운 시군구를 노선마다 서로 다르게 고른다."""
    centers = [(min(angles[s] for s in r.supplier_ids) + max(angles[s] for s in r.supplier_ids)) / 2
               for r in routes]

    def gap(a: float, b: float) -> float:
        d = abs(a - b) % 360
        return min(d, 360 - d)

    best_total, best_pick = None, None
    for pick in itertools.permutations(candidates, len(routes)):
        total = sum(gap(c, cand.bearing_deg) for c, cand in zip(centers, pick))
        if best_total is None or total < best_total:
            best_total, best_pick = total, pick
    return {r.route_id: cand for r, cand in zip(routes, best_pick)}
