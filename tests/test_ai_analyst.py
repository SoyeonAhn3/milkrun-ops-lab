from pathlib import Path
from types import SimpleNamespace

import pytest

from ai.analyst import NO_KEY, AISettings, ask, limit_reason
from ai.prompts import system_prompt
from ai.tools import AIContext
from core.data_loader import load_rules
from core.reassignment import ChangeDemand
from core.scenarios import baseline_snapshot, draft_snapshot
from core.simulation import Draft, apply_preset, load_simulation_base

ROOT = Path(__file__).resolve().parents[1]
RULES = load_rules(ROOT / "data/config/operational_rules.json")
SETTINGS = AISettings("claude-opus-5-5", "medium", 8000, 4, 5, 10)
SUMMARY = {"plan_id": "Baseline", "input_revision": 0}


class FakeClient:
    """messages.create가 미리 넣은 응답을 차례로 돌려주고 받은 인자를 기록한다. 예외를 넣으면 그 차례에 올린다."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})  # 실제 SDK처럼 부를 때의 대화를 남긴다
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def usage(i=100, o=20):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_creation_input_tokens=0, cache_read_input_tokens=0)


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def text_reply(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[text_block(text)], usage=usage())


def tool_use(tid, name, tool_input):
    block = SimpleNamespace(type="tool_use", id=tid, name=name, input=tool_input)
    return SimpleNamespace(stop_reason="tool_use", content=[block], usage=usage())


@pytest.fixture(scope="module")
def base():
    return load_simulation_base(ROOT / "data/demo/seoul", RULES)


@pytest.fixture(scope="module")
def ctx_overview(base):
    b = baseline_snapshot(base, "seoul")
    return AIContext("overview", "seoul", "서울", {"Baseline": b}, ("Baseline",), None, RULES)


@pytest.fixture(scope="module")
def ctx_sim(base):
    d6 = apply_preset("S1", base, Draft()).add(ChangeDemand("S01", 20), base)
    plans = {"Baseline": baseline_snapshot(base, "seoul"), "draft": draft_snapshot(base, d6, "seoul")}
    return AIContext("simulation", "seoul", "서울", plans, ("draft",), None, RULES)


def test_tool_result_feeds_next_call_and_answer_is_returned(ctx_overview):
    fake = FakeClient([tool_use("t1", "get_operation_summary", SUMMARY), text_reply("R05가 저적재입니다.")])
    a = ask(fake, ctx_overview, [], "저적재 노선은?", SETTINGS)
    assert a.text == "R05가 저적재입니다." and a.stop == "end_turn" and a.tool_calls[0]["name"] == "get_operation_summary"
    assert not a.tool_calls[0]["is_error"] and (a.input_tokens, a.output_tokens) == (200, 40)
    second = fake.calls[1]["messages"][-1]["content"][0]
    assert second["type"] == "tool_result" and second["tool_use_id"] == "t1" and "917.05" in second["content"]
    assert second["is_error"] is False
    first = fake.calls[0]
    assert first["model"] == "claude-opus-5-5" and first["output_config"] == {"effort": "medium"}
    assert first["max_tokens"] == 8000 and first["cache_control"] == {"type": "ephemeral"}
    assert all(t["strict"] for t in first["tools"]) and "tool_choice" not in first and "thinking" not in first
    assert [m["role"] for m in a.messages] == ["user", "assistant", "user", "assistant"]


def test_bad_tool_input_comes_back_as_error_result(ctx_overview):
    fake = FakeClient([tool_use("t1", "get_route_details", {"plan_id": "Baseline", "input_revision": 0,
                                                             "route_id": "R07"}), text_reply("조회할 수 없습니다.")])
    a = ask(fake, ctx_overview, [], "R07은?", SETTINGS)
    result = fake.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and result["content"].startswith("입력 오류") and a.tool_calls[0]["is_error"]


def test_tool_round_limit_forces_answer(ctx_overview):
    fake = FakeClient([tool_use(f"t{i}", "get_operation_summary", SUMMARY) for i in range(4)] + [text_reply("요약")])
    a = ask(fake, ctx_overview, [], "q", SETTINGS)
    assert a.stop == "tool_limit" and fake.calls[4]["tool_choice"] == {"type": "none"} and len(fake.calls) == 5
    assert all("tool_choice" not in call for call in fake.calls[:4])
    assert a.text == "요약\n\n(도구 호출 상한에 도달해 더 조회하지 못했습니다.)" and len(a.tool_calls) == 4
    assert a.messages[-1]["role"] == "assistant"  # 짝 없는 tool_use가 남지 않는다


def test_refusal_and_max_tokens_do_not_enter_history(ctx_overview):
    history = ({"role": "user", "content": "앞 질문"}, {"role": "assistant", "content": [text_block("앞 답")]})
    refused = ask(FakeClient([text_reply("", stop="refusal")]), ctx_overview, history, "q", SETTINGS)
    assert refused.stop == "refusal" and refused.text == "이 질문에는 답할 수 없습니다." and refused.messages == history
    cut = ask(FakeClient([text_reply("긴 답", stop="max_tokens")]), ctx_overview, history, "q", SETTINGS)
    assert cut.stop == "max_tokens" and cut.text == "긴 답\n\n(답이 길어 잘렸습니다.)" and cut.messages == history


def test_follow_up_keeps_previous_turns_unchanged(ctx_overview):
    first = ask(FakeClient([tool_use("t1", "get_operation_summary", SUMMARY), text_reply("6개")]),
                ctx_overview, [], "활성 노선은?", SETTINGS)
    fake = FakeClient([text_reply("917.05")])
    second = ask(fake, ctx_overview, first.messages, "비용은?", SETTINGS)
    n = len(first.messages)
    assert all(x is y for x, y in zip(second.messages[:n], first.messages))
    assert all(x is y for x, y in zip(fake.calls[0]["messages"][:n], first.messages))
    assert second.messages[n] == {"role": "user", "content": "비용은?"}


def test_api_error_leaves_history_unchanged(ctx_overview):  # Review Focus 5
    history = ({"role": "user", "content": "앞 질문"}, {"role": "assistant", "content": [text_block("앞 답")]})
    fake = FakeClient([tool_use("t1", "get_operation_summary", SUMMARY), RuntimeError("boom")])
    with pytest.raises(RuntimeError):
        ask(fake, ctx_overview, history, "q", SETTINGS)
    assert len(history) == 2


def test_unexpected_stop_reason_is_raised(ctx_overview):
    with pytest.raises(RuntimeError):
        ask(FakeClient([text_reply("x", stop="pause_turn")]), ctx_overview, [], "q", SETTINGS)


def test_system_prompt_names_basis_and_rules(ctx_sim):
    prompt = system_prompt(ctx_sim)
    for phrase in ("서울", "draft", "입력 버전 6", "Baseline", "후보", "시도를 바꾼 뒤", "도구 결과", "실제 운행 실적",
                   "Capa 위험", "90%"):
        assert phrase in prompt, phrase
    assert "현재안 미검증" not in prompt  # 검증 상태는 도구로 확인한다(실행해도 프롬프트가 그대로라 대화가 이어진다)
    assert system_prompt(ctx_sim) == prompt


def test_limit_reason():
    assert limit_reason(4, 9, SETTINGS) is None
    assert limit_reason(5, 0, SETTINGS) == "이 브라우저에서 쓸 수 있는 AI 질문 5개를 다 썼습니다."
    assert limit_reason(0, 10, SETTINGS) == "오늘 AI 질문 한도(10개)를 다 썼습니다."
    assert NO_KEY == "AI 키가 없어 계산 결과만 보입니다."
