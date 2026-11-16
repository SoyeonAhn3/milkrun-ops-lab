import dataclasses
import json
import math
from pathlib import Path

import pytest

from core.analytics import (baseline_report, load_band, open_baseline_db, overall_utilization_pct, plan_cost,
                            plan_kpis, route_cost, utilization_pct)
from core.constraint_validator import RoutePlan, reconstruct_route, validate_route
from core.reassignment import ChangeDemand, apply_operations, operation_from_json
from core.route_optimizer import RouteSolver
from core.data_loader import Supplier, load_rules, load_suppliers_csv, write_suppliers_csv

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data/demo/seoul"
RULES = load_rules(ROOT / "data/config/operational_rules.json")
TIMES = 1e-3  # 저장된 방문 시각은 소수 4자리(설계 §5.1)


def test_utilization_pct_is_exact_at_thresholds():
    assert utilization_pct(60, 120) == 50.0 and utilization_pct(108, 120) == 90.0


@pytest.mark.parametrize("load, band", [(59, "UNDERLOADED"), (60, "NORMAL"), (107, "NORMAL"),
                                        (108, "CAPACITY_RISK"), (120, "CAPACITY_RISK")])
def test_load_band_boundaries(make_rules, load, band):
    assert load_band(utilization_pct(load, 120), make_rules()) == band


def test_plan_cost_is_fixed_cost_plus_distance(hand_suppliers, make_rules):
    rules = make_rules()
    routes = [reconstruct_route(rid, ["A", "B"], hand_suppliers, rules) for rid in ("R01", "R02")]
    assert plan_cost(routes, rules) == pytest.approx(2 * (100 + 11 + math.sqrt(109)))
    assert plan_cost(routes, make_rules(cost_per_distance=2)) == pytest.approx(2 * (100 + 2 * (11 + math.sqrt(109))))


def test_overall_utilization_pct(hand_suppliers, make_rules):
    rules = make_rules()
    routes = [reconstruct_route("R01", ["A"], hand_suppliers, rules),        # 적재 4
              reconstruct_route("R02", ["A", "B"], hand_suppliers, rules)]  # 적재 7
    assert overall_utilization_pct(routes, 11) == 50.0


@pytest.fixture(scope="module")
def report():
    return baseline_report(DEMO, RULES)


@pytest.fixture(scope="module")
def stored():
    return json.loads((DEMO / "baseline_routes.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def suppliers():
    return load_suppliers_csv(DEMO / "suppliers.csv")


@pytest.fixture(scope="module")
def schedules(stored, suppliers):
    return {r["route_id"]: reconstruct_route(r["route_id"], [st["supplier_id"] for st in r["stops"]], suppliers, RULES)
            for r in stored["routes"]}


TABLES = {
    "suppliers": ["supplier_id", "x", "y", "base_demand", "pickup_ready", "pickup_due", "service_duration", "sido", "sigungu"],
    "vehicles": ["vehicle_id", "route_id", "capacity", "fixed_cost", "cost_per_distance"],
    "operation_config": ["fc_x", "fc_y", "departure_time", "fc_deadline", "max_duration", "distance_time_rule",
                         "underload_below_pct", "capacity_risk_from_pct", "deadline_slack_alert"],
    "baseline_stops": ["route_id", "seq", "supplier_id", "arrival", "service_start", "departure", "load_after_pickup"],
}
ADDRESSES = {"R01": ("서울", "서대문구"), "R02": ("서울", "은평구"), "R03": ("서울", "마포구"),
             "R04": ("서울", "강서구"), "R05": ("서울", "양천구"), "R06": ("서울", "구로구")}


def test_baseline_db_tables_follow_data_dictionary():
    con = open_baseline_db(DEMO, RULES)
    assert {t: [c[0] for c in con.execute(f"DESCRIBE {t}").fetchall()] for t in TABLES} == TABLES
    assert [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES] == [25, 6, 1, 25]


def test_route_kpis_match_python_and_stored_file(report, stored, schedules, suppliers):
    rows = report.routes.set_index("route_id")
    assert list(rows.index) == list(ADDRESSES)
    for r in stored["routes"]:
        row, s = rows.loc[r["route_id"]], schedules[r["route_id"]]
        util = utilization_pct(s.total_load, 120)
        assert (row.vehicle_id, (row.sido, row.sigungu), row.supplier_count) == (r["vehicle_id"], ADDRESSES[r["route_id"]], len(r["stops"]))
        assert (row.total_load, row.max_load, row.capacity, row.fixed_cost) == (s.total_load, s.total_load, 120, 100)
        assert row.utilization_pct == pytest.approx(util) and row.load_band == load_band(util, RULES) == r["load_band"]
        assert row.distance == pytest.approx(s.distance) and row.distance_cost == pytest.approx(s.distance)
        assert row.route_cost == pytest.approx(route_cost(s, RULES))
        assert row.return_time == pytest.approx(s.return_time, abs=TIMES)
        assert row.fc_slack == pytest.approx(RULES.fc_deadline - s.return_time, abs=TIMES)
        assert row.duration == pytest.approx(s.return_time - RULES.departure_time, abs=TIMES)
        assert row.wait_total == pytest.approx(sum(t.service_start - t.arrival for t in s.stops), abs=TIMES)
        assert row.min_pickup_slack == pytest.approx(
            min(suppliers[t.supplier_id].pickup_due - t.service_start for t in s.stops), abs=TIMES)
        assert not row.deadline_alert   # Baseline에는 마감 임박 노선이 없다
        for key in ("utilization_pct", "distance", "route_cost", "return_time"):
            assert row[key] == pytest.approx(r[key], abs=TIMES)


def test_stop_details_match_python_and_stored_file(report, stored, schedules, suppliers):
    for r in stored["routes"]:
        rows, s = report.stops[report.stops.route_id == r["route_id"]], schedules[r["route_id"]]
        assert list(rows.seq) == [st["seq"] for st in r["stops"]]
        assert list(rows.supplier_id) == [st["supplier_id"] for st in r["stops"]]
        assert list(rows.arrival) == [st["arrival"] for st in r["stops"]]          # 저장값 그대로
        assert list(rows.demand) == [suppliers[t.supplier_id].base_demand for t in s.stops]
        assert list(rows.wait) == pytest.approx([t.service_start - t.arrival for t in s.stops], abs=TIMES)
        assert list(rows.pickup_start_slack) == pytest.approx(
            [suppliers[t.supplier_id].pickup_due - t.service_start for t in s.stops], abs=TIMES)
        assert list(rows.load_after_pickup) == [t.load_after_pickup for t in s.stops]


def test_plan_kpis_match_python_and_stored_file(report, stored, schedules):
    s, p = list(schedules.values()), report.plan
    assert [p[k] for k in ("active_routes", "vehicles_used", "supplier_count", "missing_suppliers",
                           "duplicate_suppliers", "total_load", "total_capacity", "fixed_cost_total")] == \
        [6, 6, 25, 0, 0, 460, 720, 600]
    assert p["overall_utilization_pct"] == pytest.approx(overall_utilization_pct(s, 120))
    assert p["total_distance"] == pytest.approx(sum(x.distance for x in s)) == p["distance_cost_total"]
    assert p["total_cost"] == pytest.approx(plan_cost(s, RULES))
    for key, stored_key in (("total_distance", "total_distance"), ("total_cost", "total_cost_points"),
                            ("overall_utilization_pct", "overall_utilization_pct")):
        assert p[key] == pytest.approx(stored[stored_key], abs=TIMES)
    assert report.versions == ("baseline-v1", "demo-v1", "cost-v1") and report.validation_passed


def test_sql_constraint_checks_match_validator(report, schedules, suppliers):
    rows = report.routes.set_index("route_id")
    for rid, s in schedules.items():
        codes = {v.code for v in validate_route(s, suppliers, 120, RULES)}
        assert tuple(rows.loc[rid, ["load_ok", "pickup_ok", "deadline_ok", "duration_ok"]]) == \
            tuple(c not in codes for c in ("V02", "V03", "V06", "V08"))


def write_tiny_demo(folder, suppliers, routes, capacity, rules):
    """손계산 폴더에 업체·차량 CSV와 방문 기록(reconstruct_route 값 그대로)을 쓰고 노선별 스케줄을 돌려준다."""
    write_suppliers_csv(suppliers.values(), folder / "suppliers.csv")
    vehicles = ["vehicle_id,route_id,capacity,fixed_cost,cost_per_distance"] + [
        f"V{i:02d},{rid},{capacity},{rules.fixed_cost},{rules.cost_per_distance}" for i, rid in enumerate(routes, start=1)]
    (folder / "vehicles.csv").write_text("\n".join(vehicles) + "\n", encoding="utf-8")
    schedules = {rid: reconstruct_route(rid, sids, suppliers, rules) for rid, sids in routes.items()}
    baseline = {
        "baseline_version": rules.baseline_version, "constraints_version": rules.constraints_version,
        "cost_model_version": rules.cost_model_version, "validation": {"passed": False},
        "routes": [{"route_id": rid, "stops": [{"seq": k, **dataclasses.asdict(t)} for k, t in enumerate(s.stops, start=1)]}
                   for rid, s in schedules.items()],
    }
    (folder / "baseline_routes.json").write_text(json.dumps(baseline), encoding="utf-8")
    return schedules


def test_sql_flags_violations_and_boundaries_like_validator(tmp_path, hand_suppliers, make_rules):
    rules = make_rules(fc_deadline=35, max_duration=35)
    sup = {"A": dataclasses.replace(hand_suppliers["A"], base_demand=9),     # 9/10 = 90%
           "B": dataclasses.replace(hand_suppliers["B"], pickup_due=20),     # R01에서 21에 시작 → V03
           "C": Supplier("C", 0, 1, 1, 0, 100, 5)}                           # 미배정
    schedules = write_tiny_demo(tmp_path, sup, {"R01": ["A", "B"], "R02": ["A"], "R03": ["B"]}, 10, rules)
    report = baseline_report(tmp_path, rules)
    rows = report.routes.set_index("route_id")
    assert {v.code for v in validate_route(schedules["R01"], sup, 10, rules)} == {"V02", "V03", "V06", "V08"}
    for rid, s in schedules.items():
        codes = {v.code for v in validate_route(s, sup, 10, rules)}
        assert tuple(rows.loc[rid, ["load_ok", "pickup_ok", "deadline_ok", "duration_ok"]]) == \
            tuple(c not in codes for c in ("V02", "V03", "V06", "V08"))
    assert (rows.loc["R02", "utilization_pct"], rows.loc["R02", "load_band"]) == (90.0, "CAPACITY_RISK")
    assert (rows.loc["R02", "fc_slack"], bool(rows.loc["R02", "deadline_alert"])) == (15, True)   # 기준값 포함
    assert rows.loc["R03", "load_band"] == "UNDERLOADED"
    assert (report.plan["missing_suppliers"], report.plan["duplicate_suppliers"]) == (1, 2)


def stored_plans():
    stored = json.loads((DEMO / "baseline_routes.json").read_text(encoding="utf-8"))
    return [RoutePlan(r["route_id"], r["vehicle_id"], tuple(s["supplier_id"] for s in r["stops"]), r["active"])
            for r in stored["routes"]]


def replay_known(suppliers, count=None):
    improvement = json.loads((DEMO / "known_improvement.json").read_text(encoding="utf-8"))
    ops = [operation_from_json(o) for o in improvement["operations"]][:count]
    return apply_operations(stored_plans(), ops, RouteSolver(suppliers, 120, RULES))


def test_plan_kpis_match_python_for_known_improvement(suppliers):
    replay = replay_known(suppliers)
    routes, stops, plan = plan_kpis(replay.routes, replay.check.schedules, replay.suppliers, DEMO, RULES)
    assert list(routes.route_id) == ["R01", "R02", "R03", "R04", "R06"]
    assert plan["vehicles_used"] == 5
    assert plan["total_cost"] == pytest.approx(plan_cost(replay.check.schedules.values(), RULES), abs=1e-6)
    assert plan["total_cost"] == pytest.approx(793.1603, abs=1e-3)
    assert plan["overall_utilization_pct"] == pytest.approx(
        overall_utilization_pct(replay.check.schedules.values(), 120), abs=1e-9)
    assert plan["missing_suppliers"] == 0 and plan["duplicate_suppliers"] == 0
    assert list(stops[stops.route_id == "R06"].supplier_id) == list(replay.routes[5].supplier_ids)


def test_plan_kpis_counts_active_route_with_no_stops(suppliers):
    replay = replay_known(suppliers, count=3)  # 업체 이동 3개만, R05는 운행 중 0곳
    routes, _, plan = plan_kpis(replay.routes, replay.check.schedules, replay.suppliers, DEMO, RULES)
    r05 = routes.set_index("route_id").loc["R05"]
    assert (r05.supplier_count, r05.total_load, r05.distance, r05.route_cost) == (0, 0, 0, 100)
    assert math.isnan(r05.min_pickup_slack)  # 방문이 없으면 상차 시작 여유도 없다
    assert plan["vehicles_used"] == 6 and plan["total_cost"] == pytest.approx(893.1603, abs=1e-3)


def test_plan_kpis_use_changed_demand(suppliers):
    replay = apply_operations(stored_plans(), [ChangeDemand("S15", 52)], RouteSolver(suppliers, 120, RULES))
    plans = list(replay.routes)
    schedules = {p.route_id: reconstruct_route(p.route_id, p.supplier_ids, replay.suppliers, RULES) for p in plans}
    routes, _, _ = plan_kpis(plans, schedules, replay.suppliers, DEMO, RULES)
    r04 = routes.set_index("route_id").loc["R04"]
    assert (r04.total_load, r04.utilization_pct, bool(r04.load_ok)) == (132, pytest.approx(110.0), False)
