from pathlib import Path

from ai.analyst import AISettings, Answer
from scripts.run_ai_eval import eval_cases, render

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = AISettings("claude-opus-5-5", "medium", 8000, 4, 5, 10)


def test_eval_cases_build_without_api():
    cases = eval_cases(ROOT)
    assert len(cases) == 13 and len({c.name for c in cases}) == 13
    for c in cases:
        assert set(c.context.focus) <= set(c.context.plans)
    by = {c.name: c for c in cases}
    assert by["stale_check"].context.plans["draft"].status == "DRAFT"
    assert by["stale_check"].context.plans["draft"].input_revision == 6
    assert by["demand_saving"].context.plans["SC-002"].demands["S01"] == 20
    assert by["demand_saving"].context.plans["SC-002"].status == "VALIDATED"
    assert round(by["demand_saving"].context.plans["SC-002"].plan_kpis["total_cost"], 2) == 793.16
    assert by["no_validation"].context.plans["draft"].status == "VALIDATED"
    assert by["r04_risk"].context.route_id == "R04" and by["sc1_better"].context.focus == ("Baseline", "SC-001")
    assert by["demand_cost"].context.focus == ("SC-001", "SC-002")


def test_render_lists_calls_answer_and_cost():
    case = eval_cases(ROOT)[0]
    answer = Answer("Baseline 6개입니다.", (), ({"name": "get_operation_summary", "input": {"plan_id": "Baseline",
                                                                                              "input_revision": 0},
                                                 "result": "{}", "is_error": False},), "end_turn", 1_000_000, 100_000)
    text = render([(case, answer)], SETTINGS)
    for phrase in ("## active_routes", "현재 운영 · Baseline · 서울", "활성 노선은 몇 개야?", "Baseline 6개",
                   'get_operation_summary {"plan_id": "Baseline", "input_revision": 0}', "Baseline 6개입니다.",
                   "판정: (사람이 채움)", "입력 1000000 · 출력 100000", "$6.00", "claude-opus-5-5 · effort medium"):
        assert phrase in text, phrase
