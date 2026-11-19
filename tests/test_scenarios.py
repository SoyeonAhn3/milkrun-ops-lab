import importlib
import sys
from pathlib import Path

import pytest

from core.data_loader import load_rules
from core.reassignment import ChangeDemand, MoveSupplier
from core.scenarios import (baseline_snapshot, draft_from_snapshot, draft_snapshot, has_unsaved_edits, next_plan_id,
                            save_snapshot, saved_id)
from core.simulation import Draft, apply_preset, load_simulation_base

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data/demo/seoul"
RULES = load_rules(ROOT / "data/config/operational_rules.json")


@pytest.fixture(scope="module")
def base():
    return load_simulation_base(DEMO, RULES)


@pytest.fixture
def s1(base):
    return apply_preset("S1", base, Draft())


def test_baseline_snapshot_matches_baseline_report(base):
    b = baseline_snapshot(base, "seoul")
    assert (b.plan_id, b.input_revision, b.status) == ("Baseline", 0, "VALIDATED")
    assert round(b.plan_kpis["total_cost"], 2) == 917.05 and len(b.route_rows) == 6 and b.operations == ()


def test_saved_s1_keeps_result_and_ignores_later_edits(base, s1):
    sc = save_snapshot(draft_snapshot(base, s1, "seoul"), "SC-001", "R05 제거", "14:02")
    assert (sc.plan_id, sc.name, sc.input_revision, sc.saved_at) == ("SC-001", "R05 제거", 5, "14:02")
    assert round(sc.plan_kpis["total_cost"], 2) == 793.16 and len(sc.operations) == 4
    s1.add(ChangeDemand("S01", 20), base).run(base)
    assert round(sc.plan_kpis["total_cost"], 2) == 793.16


def test_only_validated_drafts_can_be_saved(base, s1):
    edited = s1.add(ChangeDemand("S01", 20), base)       # 실행 전: DRAFT
    snap = draft_snapshot(base, edited, "seoul")
    assert snap.status == "DRAFT" and snap.plan_kpis is None and snap.issues
    with pytest.raises(ValueError):
        save_snapshot(snap, "SC-001", "x", "14:00")


def test_unrun_draft_snapshot_has_preview_assignment(base):
    d = Draft().add(MoveSupplier("S21", "R05", "R06"), base)
    routes = {r["route_id"]: r for r in draft_snapshot(base, d, "seoul").routes}
    assert "S21" in routes["R06"]["supplier_ids"] and "S21" not in routes["R05"]["supplier_ids"]


def test_plan_ids_and_unsaved_edits(base, s1):
    sc = save_snapshot(draft_snapshot(base, s1, "seoul"), next_plan_id([]), "a", "14:00")
    assert sc.plan_id == "SC-001" and next_plan_id([sc]) == "SC-002"
    assert saved_id([sc], "seoul", 5) == "SC-001" and saved_id([sc], "gyeonggi", 5) is None
    assert not has_unsaved_edits(s1, [sc], "seoul") and not has_unsaved_edits(Draft(), [], "seoul")
    assert has_unsaved_edits(s1.add(ChangeDemand("S01", 20), base), [sc], "seoul")


def test_reedit_reproduces_saved_result_without_touching_it(base, s1):
    sc = save_snapshot(draft_snapshot(base, s1, "seoul"), "SC-001", "a", "14:00")
    other = Draft(revision=9).add(ChangeDemand("S01", 20), base)       # revision 10
    d = draft_from_snapshot(sc, base, other)
    assert d.revision == 15 and d.status == "VALIDATED"                # 10 + 1 + 조작 4개
    assert round(d.result.kpis[2]["total_cost"], 2) == 793.16 and len(sc.operations) == 4


def test_old_snapshot_reedits_after_code_reload(base, s1, monkeypatch):   # Review Focus 1
    sc = save_snapshot(draft_snapshot(base, s1, "seoul"), "SC-001", "a", "14:00")
    for name in [k for k in sys.modules if k == "core" or k.startswith("core.")]:
        monkeypatch.delitem(sys.modules, name)
    fresh = importlib.import_module("core.scenarios")
    assert fresh.draft_from_snapshot(sc, base, importlib.import_module("core.simulation").Draft()).status == "VALIDATED"
