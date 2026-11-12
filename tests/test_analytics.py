import math

import pytest

from core.analytics import load_band, overall_utilization_pct, plan_cost, utilization_pct
from core.constraint_validator import reconstruct_route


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
