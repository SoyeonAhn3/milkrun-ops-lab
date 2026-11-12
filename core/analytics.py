"""적재율 구간과 비용(cost-v1), DuckDB 기준 운영 KPI."""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import duckdb
import pandas as pd

from core.constraint_validator import RouteSchedule
from core.data_loader import OperationRules, load_suppliers_csv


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


CONFIG_COLUMNS = ("fc_x", "fc_y", "departure_time", "fc_deadline", "max_duration", "distance_time_rule",
                  "underload_below_pct", "capacity_risk_from_pct", "deadline_slack_alert")
STOP_COLUMNS = ("route_id", "seq", "supplier_id", "arrival", "service_start", "departure", "load_after_pickup")

# 활성 노선 1행. 거리는 좌표로 계산(이동시간 = 거리), 방문 시각은 저장값을 쓴다.
# 노선 주소로 묶으므로 한 노선에 주소가 섞이면 행이 늘어난다.
ROUTE_KPIS_SQL = """
WITH visits AS (
    SELECT b.route_id, b.seq, b.arrival, b.service_start, b.departure, b.load_after_pickup,
           s.base_demand, s.pickup_due, s.sido, s.sigungu,
           sqrt(power(s.x - coalesce(lag(s.x) OVER w, c.fc_x), 2)
                + power(s.y - coalesce(lag(s.y) OVER w, c.fc_y), 2)) AS leg,
           CASE WHEN b.seq = max(b.seq) OVER (PARTITION BY b.route_id)
                THEN sqrt(power(c.fc_x - s.x, 2) + power(c.fc_y - s.y, 2)) END AS back
    FROM baseline_stops b
    JOIN suppliers s USING (supplier_id)
    CROSS JOIN operation_config c
    WINDOW w AS (PARTITION BY b.route_id ORDER BY b.seq)
),
per_route AS (
    SELECT route_id, sido, sigungu,
           count(*) AS supplier_count,
           sum(base_demand)::BIGINT AS total_load,
           max(load_after_pickup) AS max_load,
           sum(leg) + max(back) AS distance,
           max(departure + back) AS return_time,
           sum(service_start - arrival) AS wait_total,
           bool_and(service_start <= pickup_due) AS pickup_ok
    FROM visits
    GROUP BY route_id, sido, sigungu
)
SELECT r.route_id, v.vehicle_id, r.sido, r.sigungu, r.supplier_count, r.total_load, r.max_load, v.capacity,
       r.total_load * 100.0 / v.capacity AS utilization_pct,
       CASE WHEN utilization_pct < c.underload_below_pct THEN 'UNDERLOADED'
            WHEN utilization_pct >= c.capacity_risk_from_pct THEN 'CAPACITY_RISK'
            ELSE 'NORMAL' END AS load_band,
       r.distance, v.fixed_cost, r.distance * v.cost_per_distance AS distance_cost,
       v.fixed_cost + distance_cost AS route_cost,
       r.return_time, c.fc_deadline - r.return_time AS fc_slack,
       fc_slack <= c.deadline_slack_alert AS deadline_alert,
       r.return_time - c.departure_time AS duration, r.wait_total,
       r.max_load <= v.capacity AS load_ok, r.pickup_ok,
       r.return_time <= c.fc_deadline AS deadline_ok, duration <= c.max_duration AS duration_ok
FROM per_route r
JOIN vehicles v USING (route_id)
CROSS JOIN operation_config c
ORDER BY r.route_id
"""

STOP_DETAILS_SQL = """
SELECT b.route_id, b.seq, b.supplier_id, s.x, s.y, s.base_demand AS demand, s.pickup_ready, s.pickup_due,
       s.service_duration, b.arrival, b.service_start, b.departure,
       b.service_start - b.arrival AS wait, s.pickup_due - b.service_start AS pickup_start_slack,
       b.load_after_pickup
FROM baseline_stops b
JOIN suppliers s USING (supplier_id)
ORDER BY b.route_id, b.seq
"""

PLAN_KPIS_SQL = f"""
WITH route_kpis AS ({ROUTE_KPIS_SQL})
SELECT count(*) AS active_routes,
       count(DISTINCT vehicle_id) AS vehicles_used,
       (SELECT count(*) FROM suppliers) AS supplier_count,
       (SELECT count(*) FROM suppliers
        WHERE supplier_id NOT IN (SELECT supplier_id FROM baseline_stops)) AS missing_suppliers,
       (SELECT count(*) FROM (SELECT supplier_id FROM baseline_stops
                              GROUP BY supplier_id HAVING count(*) > 1)) AS duplicate_suppliers,
       sum(total_load)::BIGINT AS total_load,
       sum(capacity)::BIGINT AS total_capacity,
       sum(total_load) * 100.0 / sum(capacity) AS overall_utilization_pct,
       sum(distance) AS total_distance,
       sum(fixed_cost)::BIGINT AS fixed_cost_total,
       sum(distance_cost) AS distance_cost_total,
       sum(route_cost) AS total_cost
FROM route_kpis
"""


@dataclass(frozen=True)
class BaselineReport:
    rules: OperationRules
    versions: tuple[str, str, str]  # baseline, constraints, cost model
    validation_passed: bool
    routes: pd.DataFrame
    stops: pd.DataFrame
    plan: dict[str, float]


def _read_baseline_routes(demo_dir: Path) -> dict:
    return json.loads((demo_dir / "baseline_routes.json").read_text(encoding="utf-8"))


def open_baseline_db(demo_dir: Path, rules: OperationRules) -> duckdb.DuckDBPyConnection:
    """고정 파일로 메모리 DB를 만든다. 테이블 이름과 열은 기획서 §3.4를 따른다."""
    stops = [{"route_id": r["route_id"], **stop} for r in _read_baseline_routes(demo_dir)["routes"] for stop in r["stops"]]
    tables = {
        "suppliers": pd.DataFrame(load_suppliers_csv(demo_dir / "suppliers.csv").values()),
        "vehicles": pd.read_csv(demo_dir / "vehicles.csv", encoding="utf-8"),
        "operation_config": pd.DataFrame([{name: getattr(rules, name) for name in CONFIG_COLUMNS}]),
        "baseline_stops": pd.DataFrame(stops, columns=STOP_COLUMNS),
    }
    con = duckdb.connect()
    for name, df in tables.items():
        con.from_df(df).create(name)
    return con


def baseline_report(demo_dir: Path, rules: OperationRules) -> BaselineReport:
    stored = _read_baseline_routes(demo_dir)
    with open_baseline_db(demo_dir, rules) as con:
        routes = con.execute(ROUTE_KPIS_SQL).df()
        stops = con.execute(STOP_DETAILS_SQL).df()
        plan = con.execute(PLAN_KPIS_SQL).df().to_dict("records")[0]
    return BaselineReport(
        rules=rules,
        versions=(stored["baseline_version"], stored["constraints_version"], stored["cost_model_version"]),
        validation_passed=stored["validation"]["passed"],
        routes=routes, stops=stops, plan=plan,
    )
