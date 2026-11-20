import dataclasses
import importlib
import json
import sys
from pathlib import Path

import pytest

from core.data_loader import load_rules
from core.reassignment import ChangeDemand, MoveSupplier
from core.scenarios import (EXPORT_NOTE, baseline_snapshot, change_summary, compare_snapshots, comparison_csv,
                            comparison_json, comparison_table, conditions_text,
                            demand_text, draft_from_snapshot, draft_snapshot, has_unsaved_edits, next_plan_id,
                            outcome_text, plan_list, save_snapshot, saved_id)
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


@pytest.fixture
def sc1(base, s1):
    return save_snapshot(draft_snapshot(base, s1, "seoul"), "SC-001", "R05 제거", "14:00")


@pytest.fixture
def sc2(base, s1):
    d = s1.add(ChangeDemand("S01", 20), base).run(base)
    return save_snapshot(draft_snapshot(base, d, "seoul"), "SC-002", "SC-002", "14:05")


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


def test_baseline_vs_s1_table_and_text(base, sc1):
    b = baseline_snapshot(base, "seoul")
    t = comparison_table(b, b, sc1)
    assert list(t.columns) == ["Baseline", "SC-001", "차이"]
    assert t.loc["예상 총비용"].tolist() == ["917.05", "793.16", "-123.89 (-13.5%)"]
    assert t.loc["운행 차량", "차이"] == "-1" and t.loc["바뀐 업체 수 (Baseline 대비)"].tolist() == ["0", "3", "+3"]
    c = compare_snapshots(b, sc1)
    assert outcome_text(c) == "노선 통합/업체 재배정으로 시뮬레이션상 예상 운송비 지수 13.5% 절감"
    assert conditions_text(b, sc1, c) == "비교 조건: 업체별 수요 같음 · 운영 제약 같음 · 비용 기준 같음 · 양쪽 검증 통과"
    assert change_summary(b, sc1) == "R05 운행 제외 · S21·S22·S23 → R06"


def test_saved_vs_saved_uses_their_own_demand_difference(base, sc1, sc2):
    assert sc2.status == "VALIDATED" and round(sc2.plan_kpis["total_cost"], 2) == 793.16
    c = compare_snapshots(sc1, sc2)
    assert not c.same_demand and demand_text(c) == "수요 조건이 다름: S01 10 → 20"
    assert outcome_text(c, "SC-001") == "예상비용 변화 없음"
    c0 = compare_snapshots(baseline_snapshot(base, "seoul"), sc2)
    assert outcome_text(c0) == "변경된 물량 조건에 맞춰 배차를 조정한 결과, 기존 운영 대비 예상비용 13.5% 절감"
    assert change_summary(baseline_snapshot(base, "seoul"), sc2) == "R05 운행 제외 · S21·S22·S23 → R06 · S01 물량 10 → 20"


def test_same_total_but_different_supplier_demand_is_different(base, s1):
    # 기획서 §11.1-18: 총량이 같아도 업체별 물량이 다르면 "수요 조건이 다름"
    d = s1.add(ChangeDemand("S01", 15), base).add(ChangeDemand("S02", 25), base).run(base)
    b, snap = baseline_snapshot(base, "seoul"), draft_snapshot(base, d, "seoul")
    assert sum(snap.demands.values()) == sum(b.demands.values())
    c = compare_snapshots(b, snap)
    assert not c.same_demand and demand_text(c) == "수요 조건이 다름: S01 10 → 15, S02 30 → 25"
    assert compare_snapshots(b, b).same_demand and demand_text(compare_snapshots(b, b)) == ""


def test_compare_rejects_missing_kpis_and_other_sido(base, sc1):
    b = baseline_snapshot(base, "seoul")
    unrun = draft_snapshot(base, Draft().add(MoveSupplier("S21", "R05", "R06"), base), "seoul")
    with pytest.raises(ValueError):
        compare_snapshots(b, unrun)
    with pytest.raises(ValueError):
        compare_snapshots(b, dataclasses.replace(sc1, sido_key="gyeonggi"))


def test_compare_rejects_invalid_plan_with_route_kpis(base, s1):
    b = baseline_snapshot(base, "seoul")
    invalid = draft_snapshot(base, s1.undo().run(base), "seoul")  # R05 업체 0곳, V11
    assert invalid.status == "INVALID" and invalid.plan_kpis is not None
    with pytest.raises(ValueError, match="only VALIDATED"):
        compare_snapshots(b, invalid)
    with pytest.raises(ValueError, match="only VALIDATED"):
        compare_snapshots(invalid, b)


def test_plan_list_rows(base, sc1):
    rows = plan_list(baseline_snapshot(base, "seoul"), [sc1])
    assert rows.iloc[0].tolist() == ["Baseline", "현재 운영", "6", "317.05", "917.05", "63.9%", "0", "기준", "통과", "—"]
    assert rows.iloc[1]["시나리오"] == "SC-001 R05 제거" and rows.iloc[1]["저장 시각"] == "14:00"
    assert rows.iloc[1]["검증"] == "통과 · 입력 버전 5" and rows.iloc[1]["수요 조건"] == "같음"


def test_csv_keeps_conditions_and_estimate_note(base, sc1, sc2):
    text = comparison_csv(baseline_snapshot(base, "seoul"), sc1, sc2).decode("utf-8-sig")
    for phrase in ("예상 총비용", "SC-001 입력 버전 5", "수요 조건이 다름: S01 10 → 20", "예상비용 변화 없음", EXPORT_NOTE):
        assert phrase in text
    assert comparison_csv(baseline_snapshot(base, "seoul"), sc1, sc2).startswith(b"\xef\xbb\xbf")  # 엑셀용 BOM


def test_json_holds_both_plans_and_reparses(base, sc1):
    b = baseline_snapshot(base, "seoul")
    data = json.loads(comparison_json(b, b, sc1))
    assert [p["plan_id"] for p in data["plans"]] == ["Baseline", "SC-001"]
    assert data["plans"][1]["operations"][3] == {"type": "deactivate_route", "route_id": "R05"}
    assert data["comparison"]["outcome"].endswith("13.5% 절감") and data["note"] == EXPORT_NOTE
