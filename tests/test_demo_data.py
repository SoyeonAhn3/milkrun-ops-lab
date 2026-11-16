import csv
import json
import shutil
from pathlib import Path

import pytest

from core.analytics import load_band, overall_utilization_pct, plan_cost, route_cost, utilization_pct
from core.baseline_generator import CapacitySearch, angular_order, assign_addresses, search_capacity
from core.constraint_validator import RoutePlan, reconstruct_route, validate_plan
from core.data_loader import load_rules, load_sidos, load_suppliers_csv, parse_solomon, sido_suppliers, supplier_id
from core.reassignment import apply_operations, operation_from_json
from core.route_optimizer import RouteSolver
from core.simulation import ScenarioNotFound
import scripts.build_demo_data as build
from scripts.build_demo_data import (CapacityNotFound, addressed_suppliers, choose_capacity, describe_scenarios,
                                     write_demo_files)

ROOT = Path(__file__).resolve().parents[1]
RULES = load_rules(ROOT / "data/config/operational_rules.json")
SIDOS = {s.key: s for s in load_sidos(ROOT / "data/config/sido.json")}
# 시도별 고정 숫자: 개선 사례 절감액과 운행 제외 노선
SAVINGS = {"seoul": (123.89, "R05"), "gyeonggi": (140.95, "R11"), "gyeongnam": (149.76, "R13")}


def load_json(name, folder):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def csv_rows(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def plans(route_objects):
    return [RoutePlan(r["route_id"], r["vehicle_id"], tuple(s["supplier_id"] for s in r["stops"]), r["active"])
            for r in route_objects]


@pytest.fixture(scope="module", params=list(SIDOS))
def sido(request):
    return SIDOS[request.param]


@pytest.fixture(scope="module")
def demo(sido):
    return ROOT / "data/demo" / sido.key


@pytest.fixture(scope="module")
def baseline(demo):
    return load_json("baseline_routes.json", demo)


@pytest.fixture(scope="module")
def improvement(demo):
    return load_json("known_improvement.json", demo)


@pytest.fixture(scope="module")
def suppliers(demo):
    return load_suppliers_csv(demo / "suppliers.csv")


@pytest.fixture(scope="module")
def regenerated(sido, baseline):
    """고정 파일의 용량으로 원본에서 그 시도 업체를 다시 탐색한 결과와 주소를 붙인 업체."""
    _, raw = parse_solomon(ROOT / "data/raw/c101.txt")
    raw = sido_suppliers({s.supplier_id: s for s in raw}, sido)
    result = search_capacity(raw, baseline["capacity"], RULES, sido.first_route_no)
    addresses = assign_addresses(result.baseline.routes, dict(angular_order(raw, RULES)), sido.candidates)
    return result, addressed_suppliers(raw, result.baseline.routes, addresses)


def fake_search(capacity, passing, no_solution=0):
    found = object() if passing else None
    return CapacitySearch(capacity, 10, no_solution, 1, int(passing), found, found)


def test_choose_capacity_prefers_preferred_then_nearest_then_raises():
    assert choose_capacity({"seoul": [fake_search(110, True), fake_search(120, True), fake_search(130, True)]}, 120) \
        == 120
    assert choose_capacity({"seoul": [fake_search(110, True), fake_search(120, False), fake_search(130, True)]}, 120) \
        == 110
    assert choose_capacity({"seoul": [fake_search(110, False), fake_search(120, False), fake_search(140, True)]}, 120) \
        == 140
    with pytest.raises(CapacityNotFound, match="미확정"):
        choose_capacity({"seoul": [fake_search(110, False, no_solution=2), fake_search(120, False)]}, 120)
    with pytest.raises(CapacityNotFound, match="없음"):
        choose_capacity({"seoul": [fake_search(110, False), fake_search(120, False)]}, 120)


def test_choose_capacity_needs_every_sido_to_pass():
    both = {"a": [fake_search(110, True), fake_search(120, True)], "b": [fake_search(110, True), fake_search(120, False)]}
    assert choose_capacity(both, 120) == 110


def test_build_writes_nothing_when_a_sido_has_no_scenario(tmp_path, monkeypatch):
    # 시도 하나라도 S2·S3 대상이 없으면 CapacityNotFound처럼 아무 파일도 쓰기 전에 멈춘다
    (tmp_path / "data/raw").mkdir(parents=True)
    (tmp_path / "data/config").mkdir()
    shutil.copy(ROOT / "data/raw/c101.txt", tmp_path / "data/raw/c101.txt")
    rules = json.loads((ROOT / "data/config/operational_rules.json").read_text(encoding="utf-8"))
    (tmp_path / "data/config/operational_rules.json").write_text(
        json.dumps({**rules, "capacity_candidates": [120]}), encoding="utf-8")
    seoul = json.loads((ROOT / "data/config/sido.json").read_text(encoding="utf-8"))["sidos"][0]
    two = [{**seoul, "key": "first"}, {**seoul, "key": "second", "first_route_no": 7}]
    (tmp_path / "data/config/sido.json").write_text(json.dumps({"sidos": two}), encoding="utf-8")
    real = build.scenario_targets

    def second_has_none(routes, solver):
        if routes[0].route_id == "R07":
            raise ScenarioNotFound("no S2")
        return real(routes, solver)

    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build, "scenario_targets", second_has_none)
    with pytest.raises(ScenarioNotFound):
        build.main()
    assert not (tmp_path / "data/demo").exists()


def test_sidos_share_no_supplier_route_or_vehicle_ids():
    supplier_ids, route_ids, vehicle_ids = [], [], []
    for sido in SIDOS.values():
        demo = ROOT / "data/demo" / sido.key
        supplier_ids += list(load_suppliers_csv(demo / "suppliers.csv"))
        for r in load_json("baseline_routes.json", demo)["routes"]:
            route_ids.append(r["route_id"])
            vehicle_ids.append(r["vehicle_id"])
    assert len(supplier_ids) == len(set(supplier_ids)) == 80
    assert len(route_ids) == len(set(route_ids)) == len(vehicle_ids) == len(set(vehicle_ids)) == 18


def test_baseline_has_six_active_routes_with_at_least_three_suppliers(sido, baseline):
    routes = baseline["routes"]
    assert [r["route_id"] for r in routes] == [f"R{n:02d}" for n in range(sido.first_route_no, sido.first_route_no + 6)]
    assert all(r["active"] and len(r["stops"]) >= 3 for r in routes)


def test_every_supplier_assigned_exactly_once_and_all_constraints_pass(sido, baseline, suppliers):
    ids = [s["supplier_id"] for r in baseline["routes"] for s in r["stops"]]
    assert sorted(ids) == sorted(supplier_id(n) for n in sido.customers)
    check = validate_plan(plans(baseline["routes"]), suppliers, baseline["capacity"], RULES)
    assert check.passed, check.violations
    assert baseline["validation"] == {"passed": True, "violations": []}


def test_routes_are_contiguous_angular_sectors(baseline, suppliers):
    line = [sid for sid, _ in angular_order(suppliers, RULES)]
    start = 0
    for r in baseline["routes"]:
        members = {s["supplier_id"] for s in r["stops"]}
        assert set(line[start:start + len(members)]) == members, r["route_id"]
        start += len(members)
    assert start == len(line)


def test_bands_include_underloaded_normal_and_capacity_risk(baseline):
    assert {r["load_band"] for r in baseline["routes"]} == {"UNDERLOADED", "NORMAL", "CAPACITY_RISK"}


def test_stored_numbers_match_recomputation(baseline, suppliers):
    capacity = baseline["capacity"]
    schedules = []
    for r in baseline["routes"]:
        s = reconstruct_route(r["route_id"], [st["supplier_id"] for st in r["stops"]], suppliers, RULES)
        schedules.append(s)
        assert [(st["seq"], st["arrival"], st["service_start"], st["departure"], st["load_after_pickup"])
                for st in r["stops"]] == [
            (k, pytest.approx(t.arrival, abs=1e-3), pytest.approx(t.service_start, abs=1e-3),
             pytest.approx(t.departure, abs=1e-3), t.load_after_pickup) for k, t in enumerate(s.stops, start=1)]
        util = utilization_pct(s.total_load, capacity)
        assert r["total_load"] == s.total_load
        assert r["utilization_pct"] == pytest.approx(util, abs=1e-3)
        assert r["load_band"] == load_band(util, RULES)
        assert r["distance"] == pytest.approx(s.distance, abs=1e-3)
        assert r["return_time"] == pytest.approx(s.return_time, abs=1e-3)
        assert r["route_cost"] == pytest.approx(route_cost(s, RULES), abs=1e-3)
    assert baseline["vehicles_used"] == 6
    assert baseline["total_distance"] == pytest.approx(sum(s.distance for s in schedules), abs=1e-3)
    assert baseline["total_cost_points"] == pytest.approx(plan_cost(schedules, RULES), abs=1e-3)
    assert baseline["overall_utilization_pct"] == pytest.approx(overall_utilization_pct(schedules, capacity), abs=1e-3)
    assert (baseline["baseline_version"], baseline["constraints_version"], baseline["cost_model_version"]) \
        == (RULES.baseline_version, RULES.constraints_version, RULES.cost_model_version)


def test_addresses_same_within_route_and_distinct_across_routes(sido, baseline, suppliers):
    route_addresses = []
    for r in baseline["routes"]:
        addresses = {(suppliers[s["supplier_id"]].sido, suppliers[s["supplier_id"]].sigungu) for s in r["stops"]}
        assert len(addresses) == 1, r["route_id"]
        route_addresses.append(addresses.pop())
    assert all(name == sido.name and sigungu for name, sigungu in route_addresses)
    assert len({sigungu for _, sigungu in route_addresses}) == 6


def test_vehicles_csv_matches_capacity_and_cost_model(demo, baseline):
    header, *rows = csv_rows(demo / "vehicles.csv")
    assert header == ["vehicle_id", "route_id", "capacity", "fixed_cost", "cost_per_distance"]
    assert [(v, r) for v, r, *_ in rows] == [(r["vehicle_id"], r["route_id"]) for r in baseline["routes"]]
    assert all(int(row[2]) == baseline["capacity"] and float(row[3]) == RULES.fixed_cost
               and float(row[4]) == RULES.cost_per_distance for row in rows)


def test_known_improvement_replays_to_stored_result(sido, baseline, improvement, suppliers):
    capacity = improvement["capacity"]
    assert capacity == baseline["capacity"]
    assert improvement["comparison"] == {"same_supplier_demand": True, "same_constraints": True, "same_cost_model": True}
    replay = apply_operations(plans(baseline["routes"]), [operation_from_json(o) for o in improvement["operations"]],
                              RouteSolver(suppliers, capacity, RULES))
    assert replay.passed
    assert list(replay.routes) == plans(improvement["after_routes"])
    after = list(replay.check.schedules.values())
    assert improvement["after_kpi"] == {
        "vehicles_used": 5,
        "total_distance": pytest.approx(sum(s.distance for s in after), abs=1e-3),
        "total_cost_points": pytest.approx(plan_cost(after, RULES), abs=1e-3),
        "overall_utilization_pct": pytest.approx(overall_utilization_pct(after, capacity), abs=1e-3)}
    before_cost = improvement["before_kpi"]["total_cost_points"]
    assert before_cost == pytest.approx(baseline["total_cost_points"], abs=1e-3)
    assert improvement["after_kpi"]["total_cost_points"] < before_cost
    assert improvement["saving_points"] == pytest.approx(before_cost - plan_cost(after, RULES), abs=1e-3)
    assert improvement["validation"] == {"before_passed": True, "after_passed": True, "after_violations": []}
    saving, removed = SAVINGS[sido.key]
    assert improvement["saving_points"] == pytest.approx(saving, abs=0.01)
    assert operation_from_json(improvement["operations"][-1]).route_id == removed


def test_regenerating_gives_identical_content(tmp_path, demo, regenerated):
    result, addressed = regenerated
    write_demo_files(result, addressed, RULES, tmp_path)
    for name in ("baseline_routes.json", "known_improvement.json"):
        assert load_json(name, tmp_path) == load_json(name, demo), name
    for name in ("suppliers.csv", "vehicles.csv"):
        assert csv_rows(tmp_path / name) == csv_rows(demo / name), name


def test_s2_finds_no_solution_and_s3_is_infeasible(sido, regenerated):
    result, addressed = regenerated
    lines = describe_scenarios(result, addressed, RULES)
    assert [line[:2] for line in lines] == ["S2", "S3"]
    assert lines[0].endswith(": NO_SOLUTION_FOUND") and lines[1].endswith(": INFEASIBLE")
    if sido.key == "seoul":
        assert lines == ["S2 업체 이동 S15 R04→R03: NO_SOLUTION_FOUND", "S3 물량 +30% S15 40→52 (R04): INFEASIBLE"]
