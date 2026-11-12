"""적재율 구간과 비용(cost-v1). Stage 1에서 DuckDB KPI가 이 파일에 더해진다."""
from typing import Iterable

from core.constraint_validator import RouteSchedule
from core.data_loader import OperationRules


def utilization_pct(load: int, capacity: int) -> float:
    # 곱하기를 먼저 해서 50%·90% 경계가 부동소수 오차 없이 정확히 나오게 한다
    return load * 100 / capacity


def load_band(util_pct: float, rules: OperationRules) -> str:
    if util_pct < rules.underload_below_pct:
        return "UNDERLOADED"
    if util_pct >= rules.capacity_risk_from_pct:
        return "CAPACITY_RISK"
    return "NORMAL"


def route_cost(schedule: RouteSchedule, rules: OperationRules) -> float:
    return rules.fixed_cost + schedule.distance * rules.cost_per_distance


def plan_cost(schedules: Iterable[RouteSchedule], rules: OperationRules) -> float:
    return sum(route_cost(s, rules) for s in schedules)


def overall_utilization_pct(schedules: Iterable[RouteSchedule], capacity: int) -> float:
    schedules = list(schedules)
    return sum(s.total_load for s in schedules) * 100 / (len(schedules) * capacity)
