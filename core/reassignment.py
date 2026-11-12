"""사용자 조작(업체 이동, 노선 운행 제외)을 노선 계획에 차례로 적용하고 영향 노선만 다시 계산한다.

Stage 2가 이 위에 Draft·revision·Undo를 얹는다.
"""
from dataclasses import dataclass, replace
from typing import Sequence

from core.constraint_validator import PlanCheck, RoutePlan, validate_plan
from core.route_optimizer import RouteSolver, RouteSolveResult


@dataclass(frozen=True)
class MoveSupplier:
    supplier_id: str
    from_route: str
    to_route: str


@dataclass(frozen=True)
class DeactivateRoute:
    route_id: str


Operation = MoveSupplier | DeactivateRoute


@dataclass(frozen=True)
class ReplayResult:
    routes: tuple[RoutePlan, ...]
    route_results: dict[str, RouteSolveResult]  # 다시 계산한 영향 노선만
    check: PlanCheck | None  # 영향 노선 중 FOUND가 아닌 것이 있으면 None

    @property
    def passed(self) -> bool:
        return self.check is not None and self.check.passed


def apply_operations(routes: Sequence[RoutePlan], operations: Sequence[Operation],
                     solver: RouteSolver) -> ReplayResult:
    plans = {r.route_id: r for r in routes}
    touched = set()
    for op in operations:
        if isinstance(op, MoveSupplier):
            source, target = plans[op.from_route], plans[op.to_route]
            if op.supplier_id not in source.supplier_ids:
                raise ValueError(f"{op.supplier_id} is not on {op.from_route}")
            plans[op.from_route] = replace(source, supplier_ids=tuple(
                sid for sid in source.supplier_ids if sid != op.supplier_id))
            plans[op.to_route] = replace(target, supplier_ids=target.supplier_ids + (op.supplier_id,))
            touched |= {op.from_route, op.to_route}
        else:
            # 남은 업체가 있어도 제외한다. 남은 업체는 검증의 V09가 잡는다
            plans[op.route_id] = replace(plans[op.route_id], active=False)

    route_results = {}
    for route_id in sorted(touched):
        if plans[route_id].active:
            result = solver.solve(plans[route_id].supplier_ids)
            route_results[route_id] = result
            if result.status == "FOUND":
                plans[route_id] = replace(plans[route_id], supplier_ids=result.sequence)

    new_routes = tuple(plans[r.route_id] for r in routes)
    check = None
    if all(result.status == "FOUND" for result in route_results.values()):
        check = validate_plan(new_routes, solver.suppliers, solver.capacity, solver.rules)
    return ReplayResult(new_routes, route_results, check)
