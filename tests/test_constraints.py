import dataclasses
import math

import pytest

from core.constraint_validator import RoutePlan, StopTime, reconstruct_route, validate_plan, validate_route


def codes(violations):
    return [(v.code, v.supplier_id) for v in violations]


def test_reconstruct_route_matches_hand_calculation(hand_suppliers, make_rules):
    s = reconstruct_route("R01", ["A", "B"], hand_suppliers, make_rules())
    assert s.route_id == "R01"
    assert s.stops == (
        StopTime("A", pytest.approx(5), pytest.approx(10), pytest.approx(15), 4),
        StopTime("B", pytest.approx(21), pytest.approx(21), pytest.approx(26), 7),
    )
    assert s.distance == pytest.approx(11 + math.sqrt(109))
    assert s.return_time == pytest.approx(26 + math.sqrt(109))
    assert s.total_load == 7


def test_validate_route_passes_hand_example(hand_suppliers, make_rules):
    rules = make_rules()
    s = reconstruct_route("R01", ["A", "B"], hand_suppliers, rules)
    assert validate_route(s, hand_suppliers, 7, rules) == []


def test_v02_load_over_capacity(hand_suppliers, make_rules):
    rules = make_rules()
    s = reconstruct_route("R01", ["A", "B"], hand_suppliers, rules)
    assert codes(validate_route(s, hand_suppliers, 6, rules)) == [("V02", "B")]


def test_v03_service_start_after_due(hand_suppliers, make_rules):
    rules = make_rules()
    sup = dict(hand_suppliers, B=dataclasses.replace(hand_suppliers["B"], pickup_due=20))
    s = reconstruct_route("R01", ["A", "B"], sup, rules)
    assert codes(validate_route(s, sup, 7, rules)) == [("V03", "B")]


def test_v06_return_after_fc_deadline(hand_suppliers, make_rules):
    rules = make_rules(fc_deadline=36)
    s = reconstruct_route("R01", ["A", "B"], hand_suppliers, rules)
    assert codes(validate_route(s, hand_suppliers, 7, rules)) == [("V06", None)]


def test_v08_route_longer_than_max_duration(hand_suppliers, make_rules):
    rules = make_rules(max_duration=30, fc_deadline=100)
    s = reconstruct_route("R01", ["A", "B"], hand_suppliers, rules)
    assert codes(validate_route(s, hand_suppliers, 7, rules)) == [("V08", None)]


def test_v01_missing_and_duplicate(hand_suppliers, make_rules):
    routes = [RoutePlan("R01", "V01", ("A",)), RoutePlan("R02", "V02", ("A",))]
    check = validate_plan(routes, hand_suppliers, 7, make_rules())
    assert {(v.code, v.supplier_id, v.detail) for v in check.violations if v.code == "V01"} \
        == {("V01", "A", "duplicate"), ("V01", "B", "missing")}
    assert not check.passed


def test_v07_too_many_routes_and_shared_vehicle(hand_suppliers, make_rules):
    routes = [RoutePlan("R01", "V01", ("A",)), RoutePlan("R02", "V01", ("B",))]
    check = validate_plan(routes, hand_suppliers, 7, make_rules(max_active_routes=1, min_suppliers_per_route=1))
    assert [v.code for v in check.violations] == ["V07", "V07"]


def test_v09_inactive_route_with_suppliers(hand_suppliers, make_rules):
    routes = [RoutePlan("R01", "V01", ("A",)), RoutePlan("R02", "V02", ("B",), active=False)]
    check = validate_plan(routes, hand_suppliers, 7, make_rules())
    assert ("V09", "R02") in {(v.code, v.route_id) for v in check.violations}
    assert not check.passed


def test_validate_plan_returns_only_active_schedules(hand_suppliers, make_rules):
    routes = [RoutePlan("R01", "V01", ("A", "B")), RoutePlan("R02", "V02", (), active=False)]
    check = validate_plan(routes, hand_suppliers, 7, make_rules(min_suppliers_per_route=1))
    assert check.passed
    assert set(check.schedules) == {"R01"}


def test_v11_active_route_needs_minimum_suppliers(hand_suppliers, make_rules):
    routes = [RoutePlan("R01", "V01", ("A", "B")), RoutePlan("R02", "V02", ())]
    check = validate_plan(routes, hand_suppliers, 7, make_rules(min_suppliers_per_route=2))
    assert [(v.code, v.route_id) for v in check.violations] == [("V11", "R02")]


def test_v11_ignores_inactive_routes_and_passes_at_minimum(hand_suppliers, make_rules):
    routes = [RoutePlan("R01", "V01", ("A", "B")), RoutePlan("R02", "V02", (), active=False)]
    assert validate_plan(routes, hand_suppliers, 7, make_rules(min_suppliers_per_route=2)).passed
