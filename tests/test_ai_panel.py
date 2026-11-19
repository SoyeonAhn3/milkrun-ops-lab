from pathlib import Path

import anthropic
import httpx2
import pytest
import streamlit as st
from streamlit.runtime.secrets import Secrets
from streamlit.testing.v1 import AppTest

import ui.ai_panel
from ai.analyst import NO_KEY, AISettings
from tests.test_ai_analyst import FakeClient, text_reply, tool_use

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "app.py")
OVERVIEW, ROUTE_PAGE = "pages/overview.py", "pages/route_management.py"
SIM_PAGE, HISTORY_PAGE = "pages/simulation.py", "pages/scenario_history.py"
SUMMARY = {"plan_id": "Baseline", "input_revision": 0}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    """개발 PC의 키(환경변수, .streamlit/secrets.toml)가 테스트에 섞이지 않게 하고, 앱 전체 질문 수는 0부터.

    AppTest는 at.secrets가 비어 있으면 디스크의 secrets.toml을 읽는 전역 st.secrets를 그대로 쓴다.
    그래서 전역 st.secrets를 빈 Secrets로 바꿔 둔다(AppTest가 at.secrets를 넣을 때와 같은 방식).
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    no_secrets = Secrets()
    no_secrets._secrets = {}
    monkeypatch.setattr(st, "secrets", no_secrets)
    ui.ai_panel.daily_counts.clear()


def fake_client(monkeypatch, replies):
    fake = FakeClient(replies)
    monkeypatch.setattr(ui.ai_panel, "make_client", lambda key: fake)
    return fake


def run_page(page, key=None):
    at = AppTest.from_file(APP, default_timeout=60)
    if key is not None:
        at.secrets["ANTHROPIC_API_KEY"] = key  # 이 실행 동안만 전역 st.secrets를 대신한다
    at.switch_page(page)
    at.run()
    assert not at.exception, at.exception
    return at


def page_text(at):
    kinds = (at.html, at.markdown, at.caption, at.info, at.warning, at.error)
    return "\n".join(e.value for kind in kinds for e in kind)


def click(at, key):
    at.button(key=key).click().run()
    assert not at.exception, at.exception
    return at


def switch(at, page):
    at.switch_page(page)
    at.run()
    assert not at.exception, at.exception
    return at


def send(at, question):
    at.chat_input(key="ai_input").set_value(question).run()
    assert not at.exception, at.exception
    return at


def test_toggle_opens_panel_and_survives_page_switch():
    at = run_page(OVERVIEW)
    assert at.button(key="ai_toggle").label == "AI Analyst 열기" and "AI Analyst" not in page_text(at)
    at = click(at, "ai_toggle")
    text = page_text(at)
    assert "AI Analyst" in text and "기준: 현재 운영 · Baseline · 서울" in text
    at = switch(at, ROUTE_PAGE)
    assert "기준: 현재 운영 · Baseline · 서울 · R01" in page_text(at) and at.button(key="ai_toggle").label == "AI 닫기"
    assert "AI Analyst" not in page_text(click(at, "ai_toggle"))


def test_no_key_shows_calculation_only():
    at = click(run_page(OVERVIEW), "ai_toggle")
    text = page_text(at)
    assert NO_KEY in text and "917.05" in text and "R04 Capa 위험" in text and not at.chat_input
    assert not [b for b in at.button if b.key.startswith("ai_example_")]


def test_answer_flow_with_fake_client(monkeypatch):
    fake = fake_client(monkeypatch, [tool_use("t1", "get_operation_summary", SUMMARY),
                                     text_reply("R05가 저적재입니다.")])
    at = click(run_page(OVERVIEW, "test"), "ai_toggle")
    assert "남은 질문 5/5" in page_text(at) and at.button(key="ai_example_0")
    text = page_text(send(at, "저적재 노선은?"))
    for phrase in ("저적재 노선은?", "R05가 저적재입니다.", "조회: get_operation_summary", "남은 질문 4/5"):
        assert phrase in text, phrase
    assert "917.05" in fake.calls[1]["messages"][-1]["content"][0]["content"]


def test_example_button_asks_that_question(monkeypatch):
    fake = fake_client(monkeypatch, [text_reply("6개입니다.")])
    at = click(run_page(OVERVIEW, "test"), "ai_toggle")
    example = at.button(key="ai_example_0").label
    text = page_text(click(at, "ai_example_0"))
    assert example in text and "6개입니다." in text and fake.calls[0]["messages"][-1]["content"] == example


def test_session_limit_switches_to_summary(monkeypatch):
    fake_client(monkeypatch, [text_reply(f"답 {i}") for i in range(5)])
    at = click(run_page(OVERVIEW, "test"), "ai_toggle")
    for i in range(5):
        send(at, f"질문 {i}")
    text = page_text(at.run())
    assert "이 브라우저에서 쓸 수 있는 AI 질문 5개를 다 썼습니다." in text and "남은 질문 0/5" in text
    assert "917.05" in text and "답 4" in text and not at.chat_input  # 지난 답은 그대로 보인다


def test_daily_limit_across_sessions(monkeypatch):
    monkeypatch.setattr(ui.ai_panel, "load_ai_settings", lambda path: AISettings("claude-opus-5-5", "medium", 8000,
                                                                                  4, 5, 3))
    fake_client(monkeypatch, [text_reply(f"답 {i}") for i in range(3)])
    first = send(send(click(run_page(OVERVIEW, "test"), "ai_toggle"), "q1"), "q2")
    second = send(click(run_page(OVERVIEW, "test"), "ai_toggle"), "q3")
    assert "남은 질문 4/5" in page_text(second.run())
    for at in (first.run(), second):
        assert "오늘 AI 질문 한도(3개)를 다 썼습니다." in page_text(at) and not at.chat_input


def test_context_change_starts_new_conversation(monkeypatch):
    fake = fake_client(monkeypatch, [text_reply("아직 변경이 없습니다."), text_reply("S1 결과입니다.")])
    at = send(click(run_page(SIM_PAGE, "test"), "ai_toggle"), "지금 안은?")
    assert "기준: 서울 편집 중인 안 · 입력 버전 0" in page_text(at) and "아직 변경이 없습니다." in page_text(at)
    text = page_text(click(at, "preset_S1"))
    assert "기준이 바뀌어 새 대화를 시작합니다." in text and "지금 안은?" not in text
    assert "기준: 서울 편집 중인 안 · 입력 버전 5 · 실행 가능 · 최적성 미보장" in text
    send(at, "S1은?")
    assert fake.calls[1]["messages"] == [{"role": "user", "content": "S1은?"}]  # 앞 대화를 넘기지 않는다


def test_panel_shows_reason_on_api_error(monkeypatch):  # Review Focus 5
    error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    fake = fake_client(monkeypatch, [text_reply("앞 답"), error, text_reply("다시 답")])
    at = send(send(click(run_page(OVERVIEW, "test"), "ai_toggle"), "앞 질문"), "실패할 질문")
    text = page_text(at)
    for phrase in ("AI 호출 실패: APIConnectionError", "917.05", "남은 질문 3/5", "앞 질문", "앞 답"):
        assert phrase in text, phrase
    send(at, "다시 질문")
    assert [m["role"] for m in fake.calls[2]["messages"]] == ["user", "assistant", "user"]  # 실패한 질문은 빠짐
    assert "실패할 질문" not in page_text(at) and "다시 답" in page_text(at)


def test_history_panel_uses_selected_plans():
    at = click(click(run_page(SIM_PAGE), "preset_S1"), "save")
    at = click(switch(at, HISTORY_PAGE), "ai_toggle")
    text = page_text(at)
    assert "기준: SC-001 · 입력 버전 5 vs Baseline" in text and "13.5% 절감" in text
    at.selectbox(key="hist_target").select("Baseline").run()
    assert "기준: 현재 운영 · Baseline · 서울" in page_text(at)


def test_history_panel_without_saved_plans():
    text = page_text(click(run_page(HISTORY_PAGE), "ai_toggle"))
    assert "기준: 현재 운영 · Baseline · 서울" in text and NO_KEY in text


def test_baseline_pages_unchanged_with_panel_open():
    at = click(click(click(run_page(SIM_PAGE), "ai_toggle"), "preset_S1"), "save")
    text = page_text(switch(at, OVERVIEW))
    assert "917.05" in text and "기준: 현재 운영 · Baseline · 서울" in text and "793.16" not in text
