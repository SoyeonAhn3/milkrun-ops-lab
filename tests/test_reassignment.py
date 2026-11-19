import json
from pathlib import Path

import pytest

from core.constraint_validator import RoutePlan
from core.data_loader import Supplier
from core.reassignment import (ChangeDemand, DeactivateRoute, MoveSupplier, apply_operations, assign,
                               operation_from_json, operation_to_json)
from core.route_optimizer import RouteSolver

DEMO = Path(__file__).resolve().parents[1] / "data/demo/seoul"
ROUTES = (RoutePlan("R01", "V01", ("S01", "S02")), RoutePlan("R02", "V02", ("S03",)), RoutePlan("R03", "V03", ("S04",)))


@pytest.fixture
def solver(make_rules):
    """FC (0,0). S01·S02는 동쪽, S03·S04는 북쪽. 수요 10, 시간창 넉넉함, 용량 100."""
    sup = {sid: Supplier(sid, x, y, 10, 0, 1000, 0)
           for sid, x, y in [("S01", 10, 0), ("S02", 12, 0), ("S03", 0, 10), ("S04", 0, 12)]}
    return RouteSolver(sup, 100, make_rules(fc_deadline=1000, max_duration=1000, min_suppliers_per_route=1))


def test_move_recomputes_only_source_and_target(solver):
    r = apply_operations(ROUTES, [MoveSupplier("S02", "R01", "R02")], solver)
    assert set(r.route_results) == {"R01", "R02"}
    assert r.routes[0].supplier_ids == ("S01",)
    assert set(r.routes[1].supplier_ids) == {"S02", "S03"}
    assert r.routes[1].supplier_ids == r.route_results["R02"].sequence
    assert r.routes[2] == ROUTES[2]
    assert r.passed


def test_deactivate_with_suppliers_left_fails_v09(solver):
    r = apply_operations(ROUTES, [DeactivateRoute("R03")], solver)
    assert not r.passed
    assert ("V09", "R03") in {(v.code, v.route_id) for v in r.check.violations}


def test_full_consolidation_passes(solver):
    r = apply_operations(ROUTES, [MoveSupplier("S04", "R03", "R02"), DeactivateRoute("R03")], solver)
    assert r.passed
    assert set(r.route_results) == {"R02"}
    assert r.routes[2] == RoutePlan("R03", "V03", (), active=False)
    assert set(r.check.schedules) == {"R01", "R02"}


def test_move_of_supplier_not_on_source_raises(solver):
    with pytest.raises(ValueError):
        apply_operations(ROUTES, [MoveSupplier("S03", "R01", "R02")], solver)


def test_change_demand_recomputes_its_route_with_new_demand(solver):
    r = apply_operations(ROUTES, [ChangeDemand("S03", 95)], solver)
    assert set(r.route_results) == {"R02"}
    assert r.suppliers["S03"].base_demand == 95 and solver.suppliers["S03"].base_demand == 10
    assert r.route_results["R02"].status == "FOUND"


def test_change_demand_over_capacity_is_infeasible(solver):
    r = apply_operations(ROUTES, [MoveSupplier("S04", "R03", "R02"), ChangeDemand("S04", 95)], solver)
    assert r.route_results["R02"].status == "INFEASIBLE" and r.check is None


def test_move_out_of_inactive_route_is_allowed(solver):
    r = apply_operations(ROUTES, [DeactivateRoute("R03"), MoveSupplier("S04", "R03", "R02")], solver)
    assert r.passed


@pytest.mark.parametrize("op", [
    MoveSupplier("S01", "R01", "R01"), MoveSupplier("S01", "R01", "R09"),
    ChangeDemand("S99", 5), ChangeDemand("S01", -1)])
def test_invalid_operations_are_rejected(solver, op):
    with pytest.raises(ValueError):
        assign(ROUTES, [op], solver.suppliers)


def test_move_into_inactive_and_double_deactivate_are_rejected(solver):
    for ops in ([DeactivateRoute("R03"), MoveSupplier("S01", "R01", "R03")],
                [DeactivateRoute("R03"), DeactivateRoute("R03")]):
        with pytest.raises(ValueError):
            assign(ROUTES, ops, solver.suppliers)


def test_operation_from_json_reads_known_improvement():
    ops = [operation_from_json(o) for o in
           json.loads((DEMO / "known_improvement.json").read_text(encoding="utf-8"))["operations"]]
    assert ops[0] == MoveSupplier("S21", "R05", "R06") and ops[-1] == DeactivateRoute("R05")


@pytest.mark.parametrize("op", [MoveSupplier("S21", "R05", "R06"), DeactivateRoute("R05"), ChangeDemand("S15", 52)])
def test_operation_json_round_trip(op):
    assert operation_from_json(operation_to_json(op)) == op
    assert operation_to_json(ChangeDemand("S15", 52)) == {"type": "change_demand", "supplier_id": "S15", "new_demand": 52}
