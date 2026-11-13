"""솔버와 독립된 경로 시간·적재 재구성과 필수 제약 V01~V09, V11 검증.

이동시간 = 유클리드 거리(rules.distance_time_rule). V04(상차 시간)와 V05(이동·대기 누락 없음)는
reconstruct_route의 계산식 자체로 보장되므로 별도 검사가 없다. V10은 Stage 2에서 다룬다.
"""
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Mapping, Sequence

from core.data_loader import OperationRules, Supplier


def distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


@dataclass(frozen=True)
class StopTime:
    supplier_id: str
    arrival: float
    service_start: float
    departure: float
    load_after_pickup: int


@dataclass(frozen=True)
class RouteSchedule:
    route_id: str
    stops: tuple[StopTime, ...]
    distance: float
    return_time: float
    total_load: int


@dataclass(frozen=True)
class RoutePlan:
    route_id: str
    vehicle_id: str
    supplier_ids: tuple[str, ...]
    active: bool = True


@dataclass(frozen=True)
class Violation:
    code: str
    route_id: str | None
    supplier_id: str | None
    detail: str


@dataclass(frozen=True)
class PlanCheck:
    schedules: dict[str, RouteSchedule]  # 활성 노선만
    violations: tuple[Violation, ...]

    @property
    def passed(self) -> bool:
        return not self.violations


def reconstruct_route(route_id: str, supplier_ids: Sequence[str], suppliers: Mapping[str, Supplier],
                      rules: OperationRules) -> RouteSchedule:
    fc = (rules.fc_x, rules.fc_y)
    pos, time, load, dist = fc, rules.departure_time, 0, 0.0
    stops = []
    for sid in supplier_ids:
        s = suppliers[sid]
        leg = distance(pos, (s.x, s.y))
        arrival = time + leg
        service_start = max(arrival, s.pickup_ready)
        time = service_start + s.service_duration
        load += s.base_demand
        dist += leg
        stops.append(StopTime(sid, arrival, service_start, time, load))
        pos = (s.x, s.y)
    back = distance(pos, fc)
    return RouteSchedule(route_id, tuple(stops), dist + back, time + back, load)


def validate_route(schedule: RouteSchedule, suppliers: Mapping[str, Supplier], capacity: int,
                   rules: OperationRules) -> list[Violation]:
    rid = schedule.route_id
    violations = []
    for stop in schedule.stops:
        if stop.load_after_pickup > capacity:
            violations.append(Violation("V02", rid, stop.supplier_id,
                                        f"load {stop.load_after_pickup} > capacity {capacity}"))
        due = suppliers[stop.supplier_id].pickup_due
        if stop.service_start > due:
            violations.append(Violation("V03", rid, stop.supplier_id,
                                        f"service_start {stop.service_start:.4f} > due {due}"))
    if schedule.return_time > rules.fc_deadline:
        violations.append(Violation("V06", rid, None,
                                    f"return {schedule.return_time:.4f} > fc_deadline {rules.fc_deadline}"))
    if schedule.return_time - rules.departure_time > rules.max_duration:
        violations.append(Violation("V08", rid, None,
                                    f"duration {schedule.return_time - rules.departure_time:.4f}"
                                    f" > max_duration {rules.max_duration}"))
    return violations


def validate_plan(routes: Sequence[RoutePlan], suppliers: Mapping[str, Supplier], capacity: int,
                  rules: OperationRules) -> PlanCheck:
    active = [r for r in routes if r.active]
    violations = []

    visits = Counter(sid for r in active for sid in r.supplier_ids)
    for sid in sorted(suppliers):
        if visits[sid] == 0:
            violations.append(Violation("V01", None, sid, "missing"))
        elif visits[sid] > 1:
            violations.append(Violation("V01", None, sid, "duplicate"))

    if len(active) > rules.max_active_routes:
        violations.append(Violation("V07", None, None,
                                    f"active routes {len(active)} > {rules.max_active_routes}"))
    routes_by_vehicle = defaultdict(list)
    for r in active:
        routes_by_vehicle[r.vehicle_id].append(r.route_id)
    for vehicle_id in sorted(routes_by_vehicle):
        if len(routes_by_vehicle[vehicle_id]) > 1:
            violations.append(Violation("V07", None, None,
                                        f"vehicle {vehicle_id} on {', '.join(routes_by_vehicle[vehicle_id])}"))

    for r in routes:
        if not r.active and r.supplier_ids:
            violations.append(Violation("V09", r.route_id, None,
                                        f"{len(r.supplier_ids)} suppliers on inactive route"))
    for r in active:
        if len(r.supplier_ids) < rules.min_suppliers_per_route:
            violations.append(Violation("V11", r.route_id, None,
                                        f"{len(r.supplier_ids)} suppliers < {rules.min_suppliers_per_route}"))

    schedules = {}
    for r in active:
        schedules[r.route_id] = reconstruct_route(r.route_id, r.supplier_ids, suppliers, rules)
        violations.extend(validate_route(schedules[r.route_id], suppliers, capacity, rules))
    return PlanCheck(schedules, tuple(violations))
