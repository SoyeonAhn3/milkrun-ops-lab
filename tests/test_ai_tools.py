import dataclasses
import json
from pathlib import Path

import pytest

from ai.analyst import AISettings, load_ai_settings
from ai.tools import TOOLS, AIContext, fallback_summary, run_tool
from core.data_loader import load_rules
from core.reassignment import ChangeDemand
from core.scenarios import baseline_snapshot, draft_snapshot, save_snapshot
from core.simulation import Draft, apply_preset, load_simulation_base

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data/demo/seoul"
RULES = load_rules(ROOT / "data/config/operational_rules.json")


@pytest.fixture(scope="module")
def base():
    return load_simulation_base(DEMO, RULES)


@pytest.fixture(scope="module")
def b(base):
    return baseline_snapshot(base, "seoul")


@pytest.fixture(scope="module")
def s1(base):
    return apply_preset("S1", base, Draft())


@pytest.fixture(scope="module")
def sc1(base, s1):
    return save_snapshot(draft_snapshot(base, s1, "seoul"), "SC-001", "R05 제거", "14:00")


@pytest.fixture(scope="module")
def d6(base, s1):
    """S1 뒤 S01 물량 20을 더하고 실행하지 않은 편집 중인 안(입력 버전 6, DRAFT)."""
    return draft_snapshot(base, s1.add(ChangeDemand("S01", 20), base), "seoul")


def ctx(page, plans, focus, route_id=None):
    return AIContext(page, "seoul", "서울", {p.plan_id: p for p in plans}, focus, route_id, RULES)


def test_tools_are_strict_with_required_inputs():
    assert [t["name"] for t in TOOLS] == ["get_operation_summary", "get_route_details", "compare_scenarios"]
    for t in TOOLS:
        schema = t["input_schema"]
        assert t["strict"] is True and schema["additionalProperties"] is False
        assert sorted(schema["required"]) == sorted(schema["properties"])


def test_summary_numbers_match_screen(b):
    out = json.loads(run_tool(ctx("overview", [b], ("Baseline",)), "get_operation_summary",
                              {"plan_id": "Baseline", "input_revision": 0})[0])
    assert out["plan_kpis"]["total_cost"] == 917.05 and out["plan_kpis"]["vehicles_used"] == 6
    assert out["plan_kpis"]["total_distance"] == 317.05 and out["plan_kpis"]["overall_utilization_pct"] == 63.9
    assert "R04 Capa 위험" in out["risks"] and "R05 저적재" in out["risks"]
    assert out["note"] == "시뮬레이션 예상값 · 비용 지수 · 실제 운행 실적 아님"


def test_saved_plan_summary_lists_changes(b, sc1):
    out = json.loads(run_tool(ctx("history", [b, sc1], ("Baseline", "SC-001")), "get_operation_summary",
                              {"plan_id": "SC-001", "input_revision": 5})[0])
    assert out["changes"]["summary"] == "R05 운행 제외 · S21·S22·S23 → R06" and out["changes"]["moved_suppliers"] == 3
    assert out["plan_kpis"]["total_cost"] == 793.16 and "SC-001 R05 제거 · 입력 버전 5" in out["basis"]


def test_stale_revision_is_rejected(b, d6):
    text, err = run_tool(ctx("simulation", [b, d6], ("draft",)), "get_operation_summary",
                         {"plan_id": "draft", "input_revision": 5})
    assert err and "draft 요청 5 · 지금 6" in text


def test_unrun_draft_has_no_route_numbers(b, d6):
    out = json.loads(run_tool(ctx("simulation", [b, d6], ("draft",)), "get_operation_summary",
                              {"plan_id": "draft", "input_revision": 6})[0])
    assert out["status"] == "DRAFT" and out["plan_kpis"] is None and "total_cost" not in json.dumps(out)
    assert out["status_text"] == "현재안 미검증" and out["issues"] == ["현재 입력은 아직 실행하지 않았습니다"]
    r01 = next(r for r in out["routes"] if r["route_id"] == "R01")
    assert r01["load_preview"] == 80 and r01["note"] == "적재 미리보기 · 시간·경로 미검증"
    detail = json.loads(run_tool(ctx("simulation", [b, d6], ("draft",)), "get_route_details",
                                 {"plan_id": "draft", "input_revision": 6, "route_id": "R01"})[0])
    assert "return_clock" not in detail and "distance" not in json.dumps(detail)


def test_tool_rejects_other_sido_route_and_bad_input(b):  # Review Focus 4
    c = ctx("route", [b], ("Baseline",), "R04")
    assert run_tool(c, "get_route_details", {"plan_id": "Baseline", "input_revision": 0, "route_id": "R07"})[1]
    assert run_tool(c, "get_operation_summary", {"plan_id": "SC-001", "input_revision": 5})[1]
    assert run_tool(c, "get_operation_summary", {"plan_id": "Baseline"})[1]  # 빠진 키
    assert run_tool(c, "get_operation_summary", {"plan_id": "Baseline", "input_revision": "0"})[1]  # 형식
    assert run_tool(c, "get_operation_summary", {"plan_id": "Baseline", "input_revision": 0, "x": 1})[1]  # 남는 키
    assert run_tool(c, "delete_route", {"route_id": "R04"})[1]  # 없는 도구
    text, err = run_tool(c, "get_operation_summary", {"plan_id": "SC-001", "input_revision": 5})
    assert err and text.startswith("입력 오류: ") and "볼 수 있는 계획: Baseline" in text


def test_route_details_use_virtual_clock(b):
    out = json.loads(run_tool(ctx("route", [b], ("Baseline",), "R05"), "get_route_details",
                              {"plan_id": "Baseline", "input_revision": 0, "route_id": "R05"})[0])
    assert [s["supplier_id"] for s in out["stops"]] == ["S23", "S22", "S21"] and out["return_clock"] == "14:29"
    assert out["distance"] == 28.2 and out["route_cost"] == 128.2 and out["fc_slack"] == "1시간 49분"


def test_deactivated_route_details(b, sc1):
    out = json.loads(run_tool(ctx("history", [b, sc1], ("Baseline", "SC-001")), "get_route_details",
                              {"plan_id": "SC-001", "input_revision": 5, "route_id": "R05"})[0])
    assert out["active"] is False and out["stops"] == []


def test_comparison_tool_matches_history_page(b, sc1):
    out = json.loads(run_tool(ctx("history", [b, sc1], ("Baseline", "SC-001")), "compare_scenarios",
                              {"plan_a": "Baseline", "revision_a": 0, "plan_b": "SC-001", "revision_b": 5})[0])
    assert out["outcome"] == "노선 통합/업체 재배정으로 시뮬레이션상 예상 운송비 지수 13.5% 절감"
    assert out["conditions"] == "비교 조건: 업체별 수요 같음 · 운영 제약 같음 · 비용 기준 같음 · 양쪽 검증 통과"
    assert {"항목": "예상 총비용", "Baseline": "917.05", "SC-001": "793.16", "차이": "-123.89 (-13.5%)"} in out["table"]


def test_comparison_without_route_kpis_is_rejected(b, d6):
    text, err = run_tool(ctx("simulation", [b, d6], ("draft",)), "compare_scenarios",
                         {"plan_a": "Baseline", "revision_a": 0, "plan_b": "draft", "revision_b": 6})
    assert err and "검증을 통과한 계획만 비교할 수 있습니다: draft 현재안 미검증" in text


def test_invalid_draft_has_no_route_numbers(base, b):  # 설계 6.3: 검증 실패 안도 거리·비용·시각 없이 미리보기만
    invalid = draft_snapshot(base, apply_preset("S1", base, Draft()).undo().run(base), "seoul")  # R05 업체 0곳, V11
    assert invalid.status == "INVALID" and invalid.plan_kpis is not None
    c = ctx("simulation", [b, invalid], ("draft",))
    out = json.loads(run_tool(c, "get_operation_summary", {"plan_id": "draft", "input_revision": 6})[0])
    assert out["status_text"] == "검증 실패" and out["plan_kpis"] is None and out["issues"] == ["V11 R05 0 suppliers < 3"]
    assert "total_cost" not in json.dumps(out) and "route_cost" not in json.dumps(out)
    r06 = next(r for r in out["routes"] if r["route_id"] == "R06")
    assert r06["load_preview"] == sum(invalid.demands[s] for s in r06["supplier_ids"])
    assert r06["note"] == "적재 미리보기 · 시간·경로 미검증"
    detail = json.loads(run_tool(c, "get_route_details", {"plan_id": "draft", "input_revision": 6, "route_id": "R06"})[0])
    assert "return_clock" not in detail and "distance" not in json.dumps(detail)
    text, err = run_tool(c, "compare_scenarios", {"plan_a": "Baseline", "revision_a": 0, "plan_b": "draft",
                                                  "revision_b": 6})
    assert err and "검증을 통과한 계획만 비교할 수 있습니다: draft 검증 실패" in text
    summary = fallback_summary(c)
    assert "입력 버전 6 · 검증 실패" in summary and "V11 R05" in summary and "예상 총비용" not in summary


def test_tools_do_not_change_snapshots(b, sc1, d6):
    plans = [b, sc1, d6]
    before = [dataclasses.asdict(p) for p in plans]
    c = ctx("history", plans, ("Baseline", "SC-001"))
    for pid, rev in (("Baseline", 0), ("SC-001", 5), ("draft", 6)):
        run_tool(c, "get_operation_summary", {"plan_id": pid, "input_revision": rev})
        run_tool(c, "get_route_details", {"plan_id": pid, "input_revision": rev, "route_id": "R05"})
    run_tool(c, "compare_scenarios", {"plan_a": "Baseline", "revision_a": 0, "plan_b": "SC-001", "revision_b": 5})
    fallback_summary(c)
    assert [dataclasses.asdict(p) for p in plans] == before


def test_context_key_and_label(b, sc1, d6):
    assert ctx("overview", [b], ("Baseline",)).label() == "현재 운영 · Baseline · 서울"
    assert ctx("route", [b], ("Baseline",), "R04").label() == "현재 운영 · Baseline · 서울 · R04"
    sim = ctx("simulation", [b, d6], ("draft",))
    assert sim.label() == "서울 편집 중인 안 · 입력 버전 6 · 현재안 미검증"
    assert sim.key() == ("simulation", "seoul", None, ("draft", 6))
    assert ctx("history", [b, sc1], ("Baseline", "SC-001")).label() == "SC-001 · 입력 버전 5 vs Baseline"
    assert ctx("history", [b], ("Baseline",)).label() == "현재 운영 · Baseline · 서울"


def test_fallback_summary_per_page(b, sc1, d6):
    assert "917.05" in fallback_summary(ctx("overview", [b], ("Baseline",)))
    route = fallback_summary(ctx("route", [b], ("Baseline",), "R05"))
    assert "R05" in route and "14:29" in route and "S23 → S22 → S21" in route
    assert "13.5% 절감" in fallback_summary(ctx("history", [b, sc1], ("Baseline", "SC-001")))
    sim = fallback_summary(ctx("simulation", [b, d6], ("draft",)))
    assert "미검증" in sim and "917.05" not in sim


def test_settings_file():
    assert load_ai_settings(ROOT / "data/config/ai_settings.json") == AISettings("claude-opus-5-5", "medium", 8000, 4, 5, 10)
