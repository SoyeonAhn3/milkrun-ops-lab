"""OR-Tools로 노선 하나(차량 1대)의 방문 순서를 계산한다. 결과는 반드시 독립 검증을 거친다.

OR-Tools는 정수만 다루므로 거리·시간을 100배 정수화한다. 이동시간은 올림, 마감은 내림, 시작 가능 시각은
올림으로 바꿔 솔버의 시각이 항상 실제 시각 이상이 되게 한다. 그래서 솔버가 가능하다고 낸 순서는 실수
계산에서도 시간창을 어기지 않는다. 벽시계 시간제한을 쓰지 않아 같은 입력이면 같은 순서가 나온다.
"""
import math
from dataclasses import dataclass
from typing import Iterable, Mapping

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from core.constraint_validator import distance, reconstruct_route, validate_route
from core.data_loader import OperationRules, Supplier

SCALE = 100


@dataclass(frozen=True)
class RouteSolveResult:
    status: str  # FOUND / NO_SOLUTION_FOUND / INFEASIBLE / ERROR
    sequence: tuple[str, ...] | None
    solver_status: str
    detail: str


class RouteSolver:
    def __init__(self, suppliers: Mapping[str, Supplier], capacity: int, rules: OperationRules):
        self.suppliers = suppliers
        self.capacity = capacity
        self.rules = rules
        # 키는 업체와 수요의 묶음. 수요만 바꾼 솔버(with_suppliers)가 이 캐시를 함께 쓴다
        self._cache: dict[frozenset[tuple[str, int]], RouteSolveResult] = {}

    def with_suppliers(self, suppliers: Mapping[str, Supplier]) -> "RouteSolver":
        """수요만 바꾼 업체 표로 같은 용량·규칙의 솔버. 수요 외 업체 값은 같아야 한다."""
        solver = RouteSolver(suppliers, self.capacity, self.rules)
        solver._cache = self._cache
        return solver

    def solve(self, supplier_ids: Iterable[str]) -> RouteSolveResult:
        ids = sorted(set(supplier_ids))
        key = frozenset((sid, self.suppliers[sid].base_demand) for sid in ids)
        if key not in self._cache:
            self._cache[key] = self._solve(ids)
        return self._cache[key]

    def _solve(self, ids: list[str]) -> RouteSolveResult:
        demand = sum(self.suppliers[sid].base_demand for sid in ids)
        if demand > self.capacity:
            # 집하만 하므로 누적 적재의 최대는 합계다. 순서와 무관하게 불가능이 입증된다
            return RouteSolveResult("INFEASIBLE", None, "NOT_RUN", f"demand {demand} > capacity {self.capacity}")
        try:
            sequence, solver_status = self._run_ortools(ids)
        except Exception as exc:
            return RouteSolveResult("ERROR", None, "EXCEPTION", repr(exc))
        if sequence is None:
            return RouteSolveResult("NO_SOLUTION_FOUND", None, solver_status, "solver returned no solution")
        schedule = reconstruct_route("solver", sequence, self.suppliers, self.rules)
        violations = validate_route(schedule, self.suppliers, self.capacity, self.rules)
        if violations:
            # 정수화 모델이 실수 검증과 어긋난 것은 모델 버그다. 숨기지 않고 오류로 낸다
            return RouteSolveResult("ERROR", None, solver_status, f"independent validation failed: {violations!r}")
        return RouteSolveResult("FOUND", sequence, solver_status, "")

    def _run_ortools(self, ids: list[str]) -> tuple[tuple[str, ...] | None, str]:
        rules = self.rules
        stops = [self.suppliers[sid] for sid in ids]
        coords = [(rules.fc_x, rules.fc_y)] + [(s.x, s.y) for s in stops]
        service = [0.0] + [s.service_duration for s in stops]

        manager = pywrapcp.RoutingIndexManager(len(coords), 1, 0)
        routing = pywrapcp.RoutingModel(manager)

        def arc_cost(i: int, j: int) -> int:
            a, b = manager.IndexToNode(i), manager.IndexToNode(j)
            return round(SCALE * distance(coords[a], coords[b]))

        def travel_and_service(i: int, j: int) -> int:
            a, b = manager.IndexToNode(i), manager.IndexToNode(j)
            return math.ceil(SCALE * distance(coords[a], coords[b])) + round(SCALE * service[a])

        routing.SetArcCostEvaluatorOfAllVehicles(routing.RegisterTransitCallback(arc_cost))
        horizon = math.floor(SCALE * rules.fc_deadline)
        routing.AddDimension(routing.RegisterTransitCallback(travel_and_service), horizon, horizon, False, "Time")
        time = routing.GetDimensionOrDie("Time")
        for node, s in enumerate(stops, start=1):
            time.CumulVar(manager.NodeToIndex(node)).SetRange(math.ceil(SCALE * s.pickup_ready),
                                                              math.floor(SCALE * s.pickup_due))
        departure = round(SCALE * rules.departure_time)
        time.CumulVar(routing.Start(0)).SetRange(departure, departure)
        time.CumulVar(routing.End(0)).SetMax(
            math.floor(SCALE * min(rules.fc_deadline, rules.departure_time + rules.max_duration)))

        params = pywrapcp.DefaultRoutingSearchParameters()
        params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
        params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GREEDY_DESCENT
        solution = routing.SolveWithParameters(params)
        solver_status = routing_enums_pb2.RoutingSearchStatus.Value.Name(routing.status())
        if solution is None:
            return None, solver_status

        sequence = []
        index = solution.Value(routing.NextVar(routing.Start(0)))
        while not routing.IsEnd(index):
            sequence.append(ids[manager.IndexToNode(index) - 1])
            index = solution.Value(routing.NextVar(index))
        return tuple(sequence), solver_status
