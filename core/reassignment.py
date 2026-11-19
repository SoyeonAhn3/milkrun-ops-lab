"""사용자 조작(업체 이동, 노선 운행 제외, 물량 변경)을 노선 계획에 차례로 적용하고 영향 노선만 다시 계산한다.

Stage 2의 Draft(core/simulation.py)가 이 위에 revision·Undo를 얹는다.
"""
import dataclasses
from dataclasses import dataclass, replace
from typing import Mapping, Sequence

from core.constraint_validator import PlanCheck, RoutePlan, validate_plan
from core.data_loader import Supplier
from core.route_optimizer import RouteSolver, RouteSolveResult


@dataclass(frozen=True)
class MoveSupplier:
    supplier_id: str
    from_route: str
    to_route: str


@dataclass(frozen=True)
class DeactivateRoute:
    route_id: str


@dataclass(frozen=True)
class ChangeDemand:
    supplier_id: str
    new_demand: int


Operation = MoveSupplier | DeactivateRoute | ChangeDemand


@dataclass(frozen=True)
class Assignment:
    routes: tuple[RoutePlan, ...]
    suppliers: dict[str, Supplier]  # 물량 변경을 반영한 실제 업체
    touched: frozenset[str]  # 업체가 들고 나거나 물량이 바뀐 노선


@dataclass(frozen=True)
class ReplayResult:
    routes: tuple[RoutePlan, ...]
    route_results: dict[str, RouteSolveResult]  # 다시 계산한 영향 노선만
    check: PlanCheck | None  # 영향 노선 중 FOUND가 아닌 것이 있으면 None
    suppliers: dict[str, Supplier]  # 계산·검증에 쓴 실제 업체

    @property
    def passed(self) -> bool:
        return self.check is not None and self.check.passed


def assign(routes: Sequence[RoutePlan], operations: Sequence[Operation],
           suppliers: Mapping[str, Supplier]) -> Assignment:
    """솔버 없이 배정과 물량만 적용한다. 적용할 수 없는 조작은 ValueError."""
    plans = {r.route_id: r for r in routes}
    effective = dict(suppliers)
    touched = set()

    def route(route_id: str) -> RoutePlan:
        if route_id not in plans:
            raise ValueError(f"unknown route {route_id}")
        return plans[route_id]

    for op in operations:
        if isinstance(op, MoveSupplier):
            source, target = route(op.from_route), route(op.to_route)
            if op.supplier_id not in source.supplier_ids:
                raise ValueError(f"{op.supplier_id} is not on {op.from_route}")
            if op.from_route == op.to_route:
                raise ValueError(f"{op.supplier_id} is already on {op.to_route}")
            if not target.active:
                raise ValueError(f"{op.to_route} is not active")
            plans[op.from_route] = replace(source, supplier_ids=tuple(
                sid for sid in source.supplier_ids if sid != op.supplier_id))
            plans[op.to_route] = replace(target, supplier_ids=target.supplier_ids + (op.supplier_id,))
            touched |= {op.from_route, op.to_route}
        elif isinstance(op, DeactivateRoute):
            if not route(op.route_id).active:
                raise ValueError(f"{op.route_id} is already inactive")
            # 남은 업체가 있어도 제외한다. 남은 업체는 검증의 V09가 잡는다
            plans[op.route_id] = replace(plans[op.route_id], active=False)
        else:
            if op.supplier_id not in effective:
                raise ValueError(f"unknown supplier {op.supplier_id}")
            if op.new_demand < 0:
                raise ValueError(f"negative demand {op.new_demand}")
            effective[op.supplier_id] = dataclasses.replace(effective[op.supplier_id], base_demand=op.new_demand)
            touched |= {r.route_id for r in plans.values() if op.supplier_id in r.supplier_ids}

    return Assignment(tuple(plans[r.route_id] for r in routes), effective, frozenset(touched))


def apply_operations(routes: Sequence[RoutePlan], operations: Sequence[Operation],
                     solver: RouteSolver) -> ReplayResult:
    assignment = assign(routes, operations, solver.suppliers)
    plans = {r.route_id: r for r in assignment.routes}
    solver = solver.with_suppliers(assignment.suppliers)

    route_results = {}
    for route_id in sorted(assignment.touched):
        if plans[route_id].active:
            result = solver.solve(plans[route_id].supplier_ids)
            route_results[route_id] = result
            if result.status == "FOUND":
                plans[route_id] = replace(plans[route_id], supplier_ids=result.sequence)

    new_routes = tuple(plans[r.route_id] for r in routes)
    check = None
    if all(result.status == "FOUND" for result in route_results.values()):
        check = validate_plan(new_routes, solver.suppliers, solver.capacity, solver.rules)
    return ReplayResult(new_routes, route_results, check, assignment.suppliers)


def operation_to_json(op: Operation) -> dict:
    """조작 한 개를 JSON 사전으로(known_improvement.json·저장안과 같은 모양)."""
    if isinstance(op, MoveSupplier):
        return {"type": "move_supplier", "supplier_id": op.supplier_id,
                "from_route": op.from_route, "to_route": op.to_route}
    if isinstance(op, DeactivateRoute):
        return {"type": "deactivate_route", "route_id": op.route_id}
    return {"type": "change_demand", "supplier_id": op.supplier_id, "new_demand": op.new_demand}


def operation_from_json(obj: dict) -> Operation:
    """known_improvement.json·저장안의 조작 한 개."""
    if obj["type"] == "move_supplier":
        return MoveSupplier(obj["supplier_id"], obj["from_route"], obj["to_route"])
    if obj["type"] == "deactivate_route":
        return DeactivateRoute(obj["route_id"])
    if obj["type"] == "change_demand":
        return ChangeDemand(obj["supplier_id"], obj["new_demand"])
    raise ValueError(f"unknown operation type {obj['type']}")
