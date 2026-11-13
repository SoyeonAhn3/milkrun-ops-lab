import dataclasses

from core.constraint_validator import reconstruct_route, validate_route
from core.data_loader import Supplier
from core.route_optimizer import RouteSolver


def line_supplier(sid, x, ready, due):
    """FC (0,0)에서 x축 위 업체, 수요 1·상차 0."""
    return Supplier(sid, x, 0, 1, ready, due, 0)


def test_time_windows_force_visit_order(make_rules):
    sup = {"S01": line_supplier("S01", 10, 50, 60), "S02": line_supplier("S02", 20, 0, 30)}
    solver = RouteSolver(sup, 10, make_rules(fc_deadline=100, max_duration=100))
    assert solver.solve(["S01", "S02"]).sequence == ("S02", "S01")


def test_capacity_overflow_is_infeasible_without_solving(hand_suppliers, make_rules):
    solver = RouteSolver(hand_suppliers, 6, make_rules())
    r = solver.solve(["A", "B"])
    assert (r.status, r.solver_status) == ("INFEASIBLE", "NOT_RUN")
    assert r.sequence is None


def test_unreachable_window_is_no_solution_found(make_rules):
    solver = RouteSolver({"S01": line_supplier("S01", 50, 0, 10)}, 10, make_rules())
    r = solver.solve(["S01"])
    assert (r.status, r.sequence) == ("NO_SOLUTION_FOUND", None)


def test_rounding_never_reports_found_for_late_arrival(make_rules):
    # 실제 도착 10.004 > 마감 10. 반올림 정수화(1000)면 솔버가 가능하다고 낸다
    solver = RouteSolver({"S01": line_supplier("S01", 10.004, 0, 10)}, 10, make_rules())
    assert solver.solve(["S01"]).status == "NO_SOLUTION_FOUND"


def test_found_sequence_passes_independent_validation(hand_suppliers, make_rules):
    rules = make_rules()
    solver = RouteSolver(hand_suppliers, 7, rules)
    r = solver.solve(["B", "A"])
    s = reconstruct_route("R", r.sequence, hand_suppliers, rules)
    assert r.status == "FOUND" and r.sequence == ("A", "B")
    assert validate_route(s, hand_suppliers, 7, rules) == []


def test_solve_is_cached_by_supplier_set(hand_suppliers, make_rules):
    solver = RouteSolver(hand_suppliers, 7, make_rules())
    assert solver.solve(["A", "B"]) is solver.solve(["B", "A"])


def test_cache_distinguishes_demand(hand_suppliers, make_rules):
    solver = RouteSolver(hand_suppliers, 7, make_rules())
    heavy = solver.with_suppliers({**hand_suppliers, "A": dataclasses.replace(hand_suppliers["A"], base_demand=5)})
    assert solver.solve(["A", "B"]).status == "FOUND"
    assert heavy.solve(["A", "B"]).status == "INFEASIBLE"
    assert solver.solve(["A", "B"]).status == "FOUND"
    assert heavy.suppliers["A"].base_demand == 5 and solver.suppliers["A"].base_demand == 4
