"""AI Analyst 패널: 네 화면의 오른쪽 칸. 키 읽기·질문 한도·대화 보관을 맡고, 질문과 도구는 ai/를 부른다.

대화는 세션 ai_chat에 맥락 키와 함께 둔다. 맥락(화면·시도·노선·기본 대상의 입력 버전)이 바뀌면 새 대화로 시작한다.
키가 없거나 질문 한도에 닿으면 질문 칸 대신 사유와 계산 결과 요약(도구와 같은 함수)을 보인다.
질문은 보낼 때 센다(실패해도 비용이 났을 수 있다). 앱 전체 셈은 서버 메모리라 앱이 다시 시작하면 0부터다.
"""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import anthropic
import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.errors import StreamlitSecretNotFoundError

from ai.analyst import NO_KEY, ask, limit_reason, load_ai_settings
from ai.tools import AIContext, fallback_summary
from ui.components import section_header

SETTINGS_PATH = Path(__file__).resolve().parents[1] / "data/config/ai_settings.json"
KST = timezone(timedelta(hours=9))


def ai_toggle() -> None:
    """제목 줄의 열기·닫기 버튼. 열림 상태는 세션 ai_open이라 화면을 옮겨도 남는다."""
    st.button("AI 닫기" if st.session_state.get("ai_open") else "AI Analyst 열기", key="ai_toggle",
              on_click=lambda: st.session_state.update(ai_open=not st.session_state.get("ai_open")))


def ai_columns() -> tuple[DeltaGenerator, DeltaGenerator | None]:
    """(본문, 패널). 닫혀 있으면 패널 없이 본문 한 칸."""
    if st.session_state.get("ai_open"):
        main, side = st.columns([2.4, 1], gap="medium")
        return main, side
    return st.container(), None


def api_key() -> str | None:
    """Streamlit Secrets → 환경변수. 키는 화면·로그에 쓰지 않는다."""
    try:
        return st.secrets["ANTHROPIC_API_KEY"]
    except (StreamlitSecretNotFoundError, KeyError):  # secrets.toml이 없거나 그 안에 키가 없음
        return os.environ.get("ANTHROPIC_API_KEY")


def make_client(key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=key)


@st.cache_resource(show_spinner=False)
def daily_counts() -> dict[str, int]:
    """앱 전체의 한국 날짜별 질문 수. 잠그지 않는다: 같은 순간 두 세션이 보내면 하나가 더 지나갈 수 있다."""
    return {}


def examples(context: AIContext) -> list[str]:
    """화면별 예시 질문(기획서 §7.7·§11.2). ID 뒤 조사는 받침에 따라 달라지므로 붙이지 않는다."""
    if context.page == "route":
        return [f"{context.route_id} 노선의 업체와 물량을 알려줘", f"{context.route_id} 노선이 위험하다는 근거는?"]
    if context.page == "simulation":
        return ["지금 편집 중인 안은 실행 가능해?", "기존 운영과 비교해 비용이 어떻게 달라져?"]
    if context.page == "history" and len(context.focus) == 2:
        return ["비교 대상이 기준보다 나아?", "두 안의 비용 차이는 왜 생겼어?"]
    return ["적재율이 가장 낮은 노선은?", "전체 예상 운송비는?", "Capa 위험 노선이 있어?"]


def show_answer(text: str, tools: tuple[str, ...]) -> None:
    st.markdown(text)
    if tools:
        st.caption("조회: " + ", ".join(tools))


def show_turn(question: str, text: str, tools: tuple[str, ...]) -> None:
    st.chat_message("user").markdown(question)
    with st.chat_message("assistant"):
        show_answer(text, tools)


def ai_panel(container: DeltaGenerator, context: AIContext) -> None:
    settings = load_ai_settings(SETTINGS_PATH)
    s = st.session_state
    s.setdefault("ai_used", 0)
    chat = s.get("ai_chat")
    restarted = chat is not None and chat["key"] != context.key() and bool(chat["turns"])
    if chat is None or chat["key"] != context.key():
        chat = s.ai_chat = {"key": context.key(), "messages": (), "turns": []}
    today = datetime.now(KST).date().isoformat()
    counts = daily_counts()
    key = api_key()
    reason = NO_KEY if key is None else limit_reason(s.ai_used, counts.get(today, 0), settings)
    with container:
        section_header("AI Analyst")
        head = st.container(border=True)  # 남은 질문은 이번 질문을 센 뒤에 채운다
        if restarted:
            st.caption("기준이 바뀌어 새 대화를 시작합니다.")
        clicked = None
        if reason is None:
            for i, example in enumerate(examples(context)):
                if st.button(example, key=f"ai_example_{i}"):
                    clicked = example
        log = st.container()
        question = None
        if reason is None:
            question = st.chat_input("질문 입력", key="ai_input") or clicked
        else:  # 지난 대화는 그대로 두고 질문 칸 대신 사유와 계산 결과
            st.warning(reason)
            st.markdown(fallback_summary(context))
        with log:
            for turn in chat["turns"]:
                show_turn(*turn)
            if question:
                s.ai_used += 1
                counts[today] = counts.get(today, 0) + 1
                st.chat_message("user").markdown(question)
                with st.chat_message("assistant"):
                    try:
                        with st.spinner("계산 결과를 조회하는 중…"):
                            answer = ask(make_client(key), context, chat["messages"], question, settings)
                    except anthropic.APIError as e:  # 키·한도·연결 오류. 대화는 그대로
                        st.error(f"AI 호출 실패: {type(e).__name__}")
                        st.markdown(fallback_summary(context))
                    else:
                        chat["messages"] = answer.messages
                        tools = tuple(c["name"] for c in answer.tool_calls)
                        chat["turns"].append((question, answer.text, tools))
                        show_answer(answer.text, tools)
        limit = settings.session_question_limit
        with head:
            st.caption(f"기준: {context.label()}")
            st.caption(f"남은 질문 {max(limit - s.ai_used, 0)}/{limit}")
