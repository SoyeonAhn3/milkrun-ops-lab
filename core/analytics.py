"""적재율 구간과 비용(cost-v1), DuckDB 운영 KPI. 같은 SQL로 Baseline과 시뮬레이션 Draft의 KPI를 낸다."""
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import duckdb
import pandas as pd

from core.constraint_validator import RoutePlan, RouteSchedule
from core.data_loader import OperationRules, Supplier, load_suppliers_csv, read_json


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

# vehicles에 있는 노선(= 운행 노선) 1행. 거리는 좌표로 계산(이동시간 = 거리), 방문 시각은 저장값을 쓴다.
# 방문이 없는 운행 노선도 고정비가 드는 0곳 노선으로 1행이 된다. {stops}는 방문 표 이름.
# 노선 주소는 업체 주소가 하나일 때만 채운다(시뮬레이션에서 다른 지역 업체가 들어오면 NULL).
# min_pickup_slack은 업체별 상차 시작 여유(상차 가능 끝 − 상차 시작) 중 가장 작은 값, 방문이 없으면 NULL.
ROUTE_KPIS_SQL = """
WITH visits AS (
    SELECT b.route_id, b.seq, b.arrival, b.service_start, b.departure, b.load_after_pickup,
           s.base_demand, s.pickup_due, s.sido, s.sigungu,
           sqrt(power(s.x - coalesce(lag(s.x) OVER w, c.fc_x), 2)
                + power(s.y - coalesce(lag(s.y) OVER w, c.fc_y), 2)) AS leg,
           CASE WHEN b.seq = max(b.seq) OVER (PARTITION BY b.route_id)
                THEN sqrt(power(c.fc_x - s.x, 2) + power(c.fc_y - s.y, 2)) END AS back
    FROM {stops} b
    JOIN suppliers s USING (supplier_id)
    CROSS JOIN operation_config c
    WINDOW w AS (PARTITION BY b.route_id ORDER BY b.seq)
),
per_route AS (
    SELECT route_id,
           CASE WHEN count(DISTINCT (sido, sigungu)) = 1 THEN min(sido) END AS sido,
           CASE WHEN count(DISTINCT (sido, sigungu)) = 1 THEN min(sigungu) END AS sigungu,
           count(*) AS supplier_count,
           sum(base_demand)::BIGINT AS total_load,
           max(load_after_pickup) AS max_load,
           sum(leg) + max(back) AS distance,
           max(departure + back) AS return_time,
           sum(service_start - arrival) AS wait_total,
           bool_and(service_start <= pickup_due) AS pickup_ok,
           min(pickup_due - service_start) AS min_pickup_slack
    FROM visits
    GROUP BY route_id
),
route_rows AS (
    SELECT v.route_id, r.sido, r.sigungu,
           coalesce(r.supplier_count, 0) AS supplier_count, coalesce(r.total_load, 0)::BIGINT AS total_load,
           coalesce(r.max_load, 0) AS max_load, coalesce(r.distance, 0.0) AS distance,
           coalesce(r.return_time, c.departure_time) AS return_time, coalesce(r.wait_total, 0.0) AS wait_total,
           coalesce(r.pickup_ok, true) AS pickup_ok, r.min_pickup_slack
    FROM vehicles v
    LEFT JOIN per_route r USING (route_id)
    CROSS JOIN operation_config c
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
       r.return_time - c.departure_time AS duration, r.wait_total, r.min_pickup_slack,
       r.max_load <= v.capacity AS load_ok, r.pickup_ok,
       r.return_time <= c.fc_deadline AS deadline_ok, duration <= c.max_duration AS duration_ok
FROM route_rows r
JOIN vehicles v USING (route_id)
CROSS JOIN operation_config c
ORDER BY r.route_id
"""

STOP_DETAILS_SQL = """
SELECT b.route_id, b.seq, b.supplier_id, s.x, s.y, s.base_demand AS demand, s.pickup_ready, s.pickup_due,
       s.service_duration, b.arrival, b.service_start, b.departure,
       b.service_start - b.arrival AS wait, s.pickup_due - b.service_start AS pickup_start_slack,
       b.load_after_pickup
FROM {stops} b
JOIN suppliers s USING (supplier_id)
ORDER BY b.route_id, b.seq
"""

PLAN_KPIS_SQL = f"""
WITH route_kpis AS ({ROUTE_KPIS_SQL})
SELECT count(*) AS active_routes,
       count(DISTINCT vehicle_id) AS vehicles_used,
       (SELECT count(*) FROM suppliers) AS supplier_count,
       (SELECT count(*) FROM suppliers
        WHERE supplier_id NOT IN (SELECT supplier_id FROM {{stops}})) AS missing_suppliers,
       (SELECT count(*) FROM (SELECT supplier_id FROM {{stops}}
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


def open_baseline_db(demo_dir: Path, rules: OperationRules) -> duckdb.DuckDBPyConnection:
    """고정 파일로 메모리 DB를 만든다. 테이블 이름과 열은 기획서 §3.4를 따른다."""
    stops = [{"route_id": r["route_id"], **stop} for r in read_json(demo_dir / "baseline_routes.json")["routes"] for stop in r["stops"]]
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


def kpi_frames(con: duckdb.DuckDBPyConnection, stops_table: str) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(노선별, 방문별, 전체) KPI. stops_table은 STOP_COLUMNS 열을 가진 방문 표."""
    return (con.execute(ROUTE_KPIS_SQL.format(stops=stops_table)).df(),
            con.execute(STOP_DETAILS_SQL.format(stops=stops_table)).df(),
            con.execute(PLAN_KPIS_SQL.format(stops=stops_table)).df().to_dict("records")[0])


def plan_kpis(routes: Sequence[RoutePlan], schedules: Mapping[str, RouteSchedule], suppliers: Mapping[str, Supplier],
              demo_dir: Path, rules: OperationRules) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """시뮬레이션 계획의 KPI. Baseline과 같은 SQL을, 실제 물량의 업체 표와 운행 노선의 차량 행으로 돌린다."""
    active = {r.route_id for r in routes if r.active}
    vehicles = pd.read_csv(demo_dir / "vehicles.csv", encoding="utf-8")
    stops = [{"route_id": rid, "seq": seq, **{f: getattr(stop, f) for f in STOP_COLUMNS[2:]}}
             for rid in sorted(active) for seq, stop in enumerate(schedules[rid].stops, start=1)]
    tables = {
        "suppliers": pd.DataFrame(suppliers.values()),
        "vehicles": vehicles[vehicles.route_id.isin(active)],
        "operation_config": pd.DataFrame([{name: getattr(rules, name) for name in CONFIG_COLUMNS}]),
        "draft_stops": pd.DataFrame(stops, columns=STOP_COLUMNS),
    }
    with duckdb.connect() as con:
        for name, df in tables.items():
            con.from_df(df).create(name)
        return kpi_frames(con, "draft_stops")


def baseline_report(demo_dir: Path, rules: OperationRules) -> BaselineReport:
    stored = read_json(demo_dir / "baseline_routes.json")
    with open_baseline_db(demo_dir, rules) as con:
        routes, stops, plan = kpi_frames(con, "baseline_stops")
    return BaselineReport(
        rules=rules,
        versions=(stored["baseline_version"], stored["constraints_version"], stored["cost_model_version"]),
        validation_passed=stored["validation"]["passed"],
        routes=routes, stops=stops, plan=plan,
    )
