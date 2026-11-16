import math
from pathlib import Path

import pytest

from core.baseline_generator import BaselineCandidate, angular_order, assign_addresses, find_improvement, search_capacity
from core.constraint_validator import RoutePlan
from core.data_loader import (AddressCandidate, Supplier, load_address_candidates, load_rules, load_sidos, parse_solomon,
                              sido_suppliers)
from core.reassignment import DeactivateRoute, MoveSupplier
from core.route_optimizer import RouteSolver

ROOT = Path(__file__).resolve().parents[1]


def c101():
    _, suppliers = parse_solomon(ROOT / "data/raw/c101.txt")
    seoul = load_sidos(ROOT / "data/config/sido.json")[0]
    return sido_suppliers({s.supplier_id: s for s in suppliers}, seoul), load_rules(ROOT / "data/config/operational_rules.json")


def at_angle(sid, deg):
    rad = math.radians(deg)
    return Supplier(sid, 10 * math.cos(rad), 10 * math.sin(rad), 1, 0, 100, 0)


def test_angular_order_cuts_at_largest_gap(make_rules):
    # FC (0,0): S01 170°, S02 -170°, S03 90°. 가장 큰 빈틈은 -170°→90° 사이라 S03에서 시작하고 S02는 190°로 펼친다
    sup = {s.supplier_id: s for s in [at_angle("S01", 170), at_angle("S02", -170), at_angle("S03", 90)]}
    order = angular_order(sup, make_rules())
    assert [sid for sid, _ in order] == ["S03", "S01", "S02"]
    assert [a for _, a in order] == pytest.approx([90, 170, 190])


def test_c101_angular_order():
    suppliers, rules = c101()
    order = angular_order(suppliers, rules)
    assert [sid for sid, _ in order] == ["S01", "S02", "S05", "S03", "S04", "S07", "S06", "S09", "S08", "S11", "S10",
                                         "S12", "S14", "S16", "S15", "S13", "S19", "S17", "S18", "S23", "S21", "S22",
                                         "S25", "S20", "S24"]


@pytest.fixture(scope="module")
def seoul_120():
    suppliers, rules = c101()
    return search_capacity(suppliers, 120, rules)


def test_search_capacity_120_matches_exact_exploration(seoul_120):
    # 기대값은 사전 탐색(OR-Tools와 독립된 정확 탐색)의 결과
    r = seoul_120
    assert (r.arcs_solved, r.arcs_no_solution) == (90, 12)
    assert (r.risk_mix_candidates, r.passing_candidates) == (207, 207)
    assert [set(p.supplier_ids) for p in r.baseline.routes] == [
        {"S01", "S02", "S05", "S03", "S04"}, {"S07", "S06", "S09", "S08", "S11"}, {"S10", "S12", "S14", "S16"},
        {"S15", "S13", "S19", "S17", "S18"}, {"S23", "S21", "S22"}, {"S25", "S20", "S24"}]
    assert [(p.route_id, p.vehicle_id) for p in r.baseline.routes] == [(f"R0{k}", f"V0{k}") for k in range(1, 7)]
    assert r.baseline.cost == pytest.approx(917.05, abs=0.01)
    assert r.improvement.removed_route == "R05"
    assert {(op.supplier_id, op.to_route) for op in r.improvement.operations if isinstance(op, MoveSupplier)} \
        == {("S21", "R06"), ("S22", "R06"), ("S23", "R06")}
    assert r.improvement.operations[-1] == DeactivateRoute("R05")
    assert r.improvement.cost_before - r.improvement.cost_after == pytest.approx(123.89, abs=0.01)
    assert r.improvement.replay.passed


def test_search_capacity_numbers_routes_from_first_route_no(seoul_120):
    suppliers, rules = c101()
    result = search_capacity(suppliers, 120, rules, first_route_no=7)
    assert [(r.route_id, r.vehicle_id) for r in result.baseline.routes] == [
        (f"R{n:02d}", f"V{n:02d}") for n in range(7, 13)]
    assert [r.supplier_ids for r in result.baseline.routes] == [r.supplier_ids for r in seoul_120.baseline.routes]
    assert result.improvement.removed_route == "R11"


def raise_in_ortools(monkeypatch):
    """OR-Tools 호출이 예외를 내는 상황. RouteSolver는 이를 ERROR 결과로 바꾼다."""
    def boom(self, ids):
        raise RuntimeError("ortools crashed")
    monkeypatch.setattr(RouteSolver, "_run_ortools", boom)


def test_search_capacity_raises_on_solver_error_instead_of_counting_no_solution(monkeypatch, make_rules):
    raise_in_ortools(monkeypatch)
    sup = {s.supplier_id: s for s in [at_angle("S01", 80), at_angle("S02", 90), at_angle("S03", 100)]}
    with pytest.raises(RuntimeError, match="ortools crashed"):
        search_capacity(sup, 100, make_rules())


def test_find_improvement_raises_on_solver_error(monkeypatch, make_rules):
    raise_in_ortools(monkeypatch)
    sup = {s.supplier_id: s for s in [at_angle("S01", 80), at_angle("S02", 90), at_angle("S03", 100),
                                      at_angle("S04", 110)]}
    candidate = BaselineCandidate((2,), (RoutePlan("R01", "V01", ("S01", "S02")),
                                         RoutePlan("R02", "V02", ("S03", "S04"))), 10_000)
    with pytest.raises(RuntimeError, match="ortools crashed"):
        find_improvement(candidate, RouteSolver(sup, 100, make_rules()))


def test_assign_addresses_matches_bearing_and_is_distinct():
    routes = [RoutePlan("R01", "V01", ("S01", "S02")), RoutePlan("R02", "V02", ("S03", "S04"))]
    angles = {"S01": 75, "S02": 85, "S03": 165, "S04": 175}
    candidates = [AddressCandidate("서울", "마포구", 83.7), AddressCandidate("서울", "강서구", 146.6),
                  AddressCandidate("인천", "계양구", 175.1)]
    got = assign_addresses(routes, angles, candidates)
    assert {k: v.sigungu for k, v in got.items()} == {"R01": "마포구", "R02": "계양구"}


def test_address_candidates_file_loads():
    candidates = load_address_candidates(ROOT / "data/config/virtual_addresses.json")
    assert len(candidates) == 10
    assert candidates[2] == AddressCandidate("서울", "마포구", 83.7)
