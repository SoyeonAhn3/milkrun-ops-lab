import dataclasses
import hashlib
import importlib
import sys
from pathlib import Path

import pytest

from core.data_loader import load_rules
from core.reassignment import ChangeDemand, DeactivateRoute, MoveSupplier, assign
from core.route_optimizer import RouteSolver
from core.constraint_validator import RoutePlan
from core.simulation import (Draft, ScenarioNotFound, apply_preset, compare, demand_changes, load_simulation_base,
                             moved_suppliers, nearest_supplier, preset_operations, risk_changes, route_deltas,
                             scenario_targets)

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data/demo/seoul"
RULES = load_rules(ROOT / "data/config/operational_rules.json")


@pytest.fixture(scope="module")
def base():
    return load_simulation_base(DEMO, RULES)


def test_scenario_targets_keep_seoul_presets(base):
    t = scenario_targets(base.routes, base.solver)
    assert t.move == MoveSupplier("S15", "R04", "R03")
    assert t.demand == ChangeDemand("S15", 52)
    assert preset_operations("S2", base) == (t.move,) and preset_operations("S3", base) == (t.demand,)


def test_scenario_targets_stop_without_capacity_risk_route(base):
    light = {sid: dataclasses.replace(s, base_demand=1) for sid, s in base.suppliers.items()}
    with pytest.raises(ScenarioNotFound):
        scenario_targets(base.routes, base.solver.with_suppliers(light))


def test_presets_work_after_code_reload(base, monkeypatch):
    # 앱이 켜진 채 코드 파일이 바뀌면 Streamlit은 프로젝트 모듈을 모두 다시 읽지만 서버 캐시(base)는 남긴다.
    # 캐시에 예전 코드로 만든 조작이 있으면 새 코드의 isinstance 판정을 통과하지 못한다.
    # 열어 둔 탭의 세션 Draft도 예전 코드의 것이라 그 메서드는 예전 판정을 쓴다
    open_tab = Draft()
    for name in [k for k in sys.modules if k == "core" or k.startswith("core.")]:
        monkeypatch.delitem(sys.modules, name)
    fresh = importlib.import_module("core.simulation")
    assert fresh.Draft is not Draft
    for draft in (open_tab, fresh.Draft()):
        assert fresh.apply_preset("S1", base, draft).status == "VALIDATED"
        assert fresh.apply_preset("S2", base, draft).status == "NO_SOLUTION_FOUND"


def test_scenario_targets_raise_on_solver_error(base, monkeypatch):
    # 솔버 오류를 "해 미발견"으로 세거나 건너뛰지 않는다. 건너뛰면 S2 대상이 조용히 바뀐다
    def boom(self, ids):
        raise RuntimeError("ortools crashed")
    monkeypatch.setattr(RouteSolver, "_run_ortools", boom)
    with pytest.raises(RuntimeError, match="ortools crashed"):
        scenario_targets(base.routes, RouteSolver(base.suppliers, base.capacity, base.rules))


def file_hashes(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.is_file()}


def test_s1_validates_and_matches_known_improvement(base):
    d = apply_preset("S1", base, Draft())
    assert d.status == "VALIDATED" and d.can_save and len(d.operations) == 4 and d.revision == 5
    c = compare(base, d.result)
    assert c.same_demand and c.after["vehicles_used"] == 5
    assert c.after["total_distance"] == pytest.approx(293.1603, abs=1e-3)
    assert c.cost_diff == pytest.approx(793.1603 - 917.0504, abs=1e-3)
    assert c.cost_pct == pytest.approx(-13.51, abs=0.01)


def test_s1_undo_once_is_invalid_v11_with_empty_running_route(base):
    d = apply_preset("S1", base, Draft()).undo().run(base)
    assert d.status == "INVALID"
    assert {(v.code, v.route_id) for v in d.result.replay.check.violations} == {("V11", "R05")}
    assert d.result.kpis[2]["total_cost"] == pytest.approx(893.1603, abs=1e-3)


def test_s1_undo_twice_is_invalid_v11_with_one_supplier(base):
    d = apply_preset("S1", base, Draft()).undo().undo().run(base)
    assert d.status == "INVALID"
    assert [v.code for v in d.result.replay.check.violations] == ["V11"]


def test_deactivate_with_suppliers_left_is_invalid_v09(base):
    d = Draft().add(DeactivateRoute("R05"), base).run(base)
    assert d.status == "INVALID" and "V09" in {v.code for v in d.result.replay.check.violations}


def test_s2_no_solution_found_and_s3_infeasible(base):
    s2, s3 = apply_preset("S2", base, Draft()), apply_preset("S3", base, Draft())
    assert s2.operations == (MoveSupplier("S15", "R04", "R03"),) and s2.status == "NO_SOLUTION_FOUND"
    assert s2.result.replay.route_results["R03"].status == "NO_SOLUTION_FOUND" and s2.result.kpis is None
    assert s3.operations == (ChangeDemand("S15", 52),) and s3.status == "INFEASIBLE"
    assert "132 > capacity 120" in s3.result.replay.route_results["R04"].detail


def test_single_move_touches_only_source_and_target(base):
    d = Draft().add(MoveSupplier("S12", "R03", "R02"), base).run(base)
    assert set(d.result.replay.route_results) == {"R02", "R03"}
    after = {r.route_id: r for r in d.result.replay.routes}
    assert all(after[r.route_id] == r for r in base.routes if r.route_id not in {"R02", "R03"})


def test_stacked_changes_recompute_every_touched_route(base):
    d = (Draft().add(MoveSupplier("S12", "R03", "R02"), base).run(base)
         .add(MoveSupplier("S01", "R01", "R02"), base).run(base))
    assert set(d.result.replay.route_results) == {"R01", "R02", "R03"}


def test_edit_after_run_invalidates_and_locks_save(base):
    d = apply_preset("S1", base, Draft())
    for edited in (d.undo(), d.reset(), d.add(ChangeDemand("S01", 11), base)):
        assert edited.revision == d.revision + 1 and edited.status == "DRAFT" and not edited.can_save
        assert edited.result is d.result  # 이전 결과는 남아 "이전 입력의 결과"로 보인다


def test_undo_without_operations_is_rejected():
    with pytest.raises(ValueError):
        Draft().undo()


def test_reset_restores_baseline_assignment_and_demand(base):
    d = apply_preset("S3", base, Draft()).reset()
    a = assign(base.routes, d.operations, base.suppliers)
    assert a.routes == base.routes and a.suppliers == base.suppliers


def test_demand_change_marks_different_demand(base):
    d = Draft().add(ChangeDemand("S01", 20), base).add(ChangeDemand("S02", 20), base).run(base)  # 10+30 → 20+20
    c = compare(base, d.result)
    assert not c.same_demand and c.demand_changes == (("S01", 10, 20), ("S02", 30, 20))


def test_demand_changed_back_counts_as_same_demand(base):
    d = Draft().add(ChangeDemand("S01", 20), base).add(ChangeDemand("S01", 10), base).run(base)
    assert compare(base, d.result).same_demand


def test_move_and_move_back_has_no_moved_suppliers(base):
    d = (Draft().add(MoveSupplier("S12", "R03", "R02"), base)
         .add(MoveSupplier("S12", "R02", "R03"), base).run(base))
    assert d.status == "VALIDATED" and moved_suppliers(base.routes, d.result.replay.routes) == []


def test_moved_suppliers_lists_net_moves(base):
    d = apply_preset("S1", base, Draft())
    assert moved_suppliers(base.routes, d.result.replay.routes) == [
        ("S21", "R05", "R06"), ("S22", "R05", "R06"), ("S23", "R05", "R06")]


def test_preset_discards_previous_operations(base):
    d = apply_preset("S3", base, Draft().add(MoveSupplier("S12", "R03", "R02"), base))
    assert d.operations == (ChangeDemand("S15", 52),)


def test_solver_exception_is_error(base, monkeypatch):
    fresh = dataclasses.replace(base, solver=RouteSolver(base.suppliers, base.capacity, base.rules))

    def boom(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(RouteSolver, "_run_ortools", boom)
    assert Draft().add(MoveSupplier("S12", "R03", "R02"), fresh).run(fresh).status == "ERROR"


def test_compare_without_kpis_is_rejected(base):
    with pytest.raises(ValueError):
        compare(base, apply_preset("S2", base, Draft()).result)


def test_simulation_leaves_baseline_untouched(base):
    before = (base.routes, dict(base.suppliers), dict(base.baseline.plan), file_hashes(DEMO))
    apply_preset("S1", base, Draft())
    apply_preset("S3", base, Draft())
    assert before == (base.routes, dict(base.suppliers), base.baseline.plan, file_hashes(DEMO))


def test_cost_is_fixed_plus_distance(base):
    plan = apply_preset("S1", base, Draft()).result.kpis[2]
    assert plan["total_cost"] == pytest.approx(plan["fixed_cost_total"] + plan["distance_cost_total"], abs=1e-9)


def test_route_deltas_show_detour_for_s13_into_r05(base):
    d = Draft().add(MoveSupplier("S13", "R04", "R05"), base).run(base)
    deltas = {x.route_id: x for x in route_deltas(base, d.result)}
    assert set(deltas) == {"R04", "R05"}
    assert deltas["R05"].distance_ratio == pytest.approx(66.88 / 28.20, abs=0.01) and deltas["R05"].detour
    assert not deltas["R04"].detour and deltas["R04"].utilization == (pytest.approx(100.0), pytest.approx(75.0))


def test_route_deltas_flag_s1_duration_and_deactivated_route(base):
    deltas = {x.route_id: x for x in route_deltas(base, apply_preset("S1", base, Draft()).result)}
    assert set(deltas) == {"R05", "R06"}
    assert deltas["R06"].distance_ratio == pytest.approx(1.13, abs=0.01)
    assert deltas["R06"].duration_ratio > 3 and deltas["R06"].detour
    assert not deltas["R05"].active and deltas["R05"].distance_ratio is None and not deltas["R05"].detour


def test_risk_changes_for_s1_and_s13(base):
    assert risk_changes(base, apply_preset("S1", base, Draft()).result) == (
        [("R05", "UNDERLOADED")], [("R06", "CAPACITY_RISK")])
    d = Draft().add(MoveSupplier("S13", "R04", "R05"), base).run(base)
    assert risk_changes(base, d.result) == ([("R04", "CAPACITY_RISK"), ("R05", "UNDERLOADED")], [])


def test_nearest_supplier_and_empty_route(base):
    sid, dist = nearest_supplier(base, "S13", base.routes[4])  # R05
    assert sid in base.routes[4].supplier_ids and dist > 0
    assert nearest_supplier(base, "S13", RoutePlan("R05", "V05", ()))[0] is None


def test_route_deltas_include_demand_only_change(base):
    d = Draft().add(ChangeDemand("S01", 13), base).run(base)  # R01 적재 70 → 73
    deltas = route_deltas(base, d.result)
    assert [x.route_id for x in deltas] == ["R01"]
    assert deltas[0].utilization == (pytest.approx(58.33, abs=0.01), pytest.approx(60.83, abs=0.01))


def test_demand_changes_work_without_route_kpis(base):
    d = apply_preset("S3", base, Draft())  # R04 불가능 → 경로 KPI 없음
    assert d.result.kpis is None and demand_changes(base, d.result.replay.suppliers) == (("S15", 40, 52),)


def test_comparison_diff_is_after_minus_before(base):
    c = compare(base, apply_preset("S1", base, Draft()).result)
    assert c.diff("vehicles_used") == -1
    assert c.diff("total_distance") == pytest.approx(293.1603 - 317.0504, abs=1e-3)
    assert c.diff("overall_utilization_pct") == pytest.approx(c.after["overall_utilization_pct"] - 460 * 100 / 720)
    assert c.cost_diff == c.diff("total_cost") and c.cost_pct == pytest.approx(-13.51, abs=0.01)
