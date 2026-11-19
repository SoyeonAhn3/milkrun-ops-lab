"""AI Analyst 질문 반복과 설정·질문 한도. Streamlit을 쓰지 않는다(평가 스크립트가 화면 없이 부른다)."""
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ai.prompts import system_prompt
from ai.tools import TOOLS, AIContext, run_tool
from core.data_loader import read_json


@dataclass(frozen=True)
class AISettings:
    model: str
    effort: str
    max_tokens: int
    max_tool_rounds: int  # 질문 하나에서 도구를 실행하는 왕복 상한
    session_question_limit: int
    daily_question_limit: int  # 앱 전체, 한국 시각 날짜별


def load_ai_settings(path: Path) -> AISettings:
    return AISettings(**read_json(path))


NO_KEY = "AI 키가 없어 계산 결과만 보입니다."
TOOL_LIMIT_NOTE = "\n\n(도구 호출 상한에 도달해 더 조회하지 못했습니다.)"
CUT_NOTE = "\n\n(답이 길어 잘렸습니다.)"
REFUSED = "이 질문에는 답할 수 없습니다."


@dataclass(frozen=True)
class Answer:
    text: str
    messages: tuple  # 이번 질문까지의 대화. 앞 턴은 받은 객체 그대로(고치면 thinking 블록이 버려진다)
    tool_calls: tuple[dict, ...]  # {"name", "input", "result", "is_error"}
    stop: str  # end_turn | tool_limit | max_tokens | refusal
    input_tokens: int  # 캐시에 쓰거나 캐시에서 읽은 입력 포함
    output_tokens: int


def ask(client, context: AIContext, history: Sequence[dict], question: str, settings: AISettings) -> Answer:
    """질문 하나를 도구 왕복과 함께 끝까지 묻는다. history는 바꾸지 않는다. API 예외는 잡지 않는다."""
    messages = [*history, {"role": "user", "content": question}]
    system = system_prompt(context)
    calls: list[dict] = []
    rounds = input_tokens = output_tokens = 0
    while True:
        # 도구 왕복이 상한에 닿으면 도구 없이 답하게 한다(멈추면 짝 없는 tool_use가 남아 다음 질문이 API 오류가 된다)
        forced = {"tool_choice": {"type": "none"}} if rounds >= settings.max_tool_rounds else {}
        response = client.messages.create(
            model=settings.model, max_tokens=settings.max_tokens, system=system, tools=TOOLS, messages=messages,
            output_config={"effort": settings.effort}, cache_control={"type": "ephemeral"}, **forced)
        u = response.usage
        input_tokens += u.input_tokens + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
        output_tokens += u.output_tokens
        stop = response.stop_reason
        text = "".join(block.text for block in response.content if block.type == "text")
        if stop in ("max_tokens", "refusal"):  # 끝나지 않은 턴은 대화에 남기지 않는다
            return Answer(text + CUT_NOTE if stop == "max_tokens" else REFUSED, tuple(history), tuple(calls), stop,
                          input_tokens, output_tokens)
        if stop not in ("tool_use", "end_turn"):
            raise RuntimeError(f"처리하지 않는 stop_reason: {stop}")
        messages.append({"role": "assistant", "content": response.content})
        if stop == "end_turn":
            if forced:
                return Answer(text + TOOL_LIMIT_NOTE, tuple(messages), tuple(calls), "tool_limit", input_tokens,
                              output_tokens)
            return Answer(text, tuple(messages), tuple(calls), "end_turn", input_tokens, output_tokens)
        results = []
        for block in response.content:
            if block.type == "tool_use":
                result, is_error = run_tool(context, block.name, block.input)
                calls.append({"name": block.name, "input": block.input, "result": result, "is_error": is_error})
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": result,
                                "is_error": is_error})
        messages.append({"role": "user", "content": results})
        rounds += 1


def limit_reason(session_used: int, daily_used: int, settings: AISettings) -> str | None:
    if session_used >= settings.session_question_limit:
        return f"이 브라우저에서 쓸 수 있는 AI 질문 {settings.session_question_limit}개를 다 썼습니다."
    if daily_used >= settings.daily_question_limit:
        return f"오늘 AI 질문 한도({settings.daily_question_limit}개)를 다 썼습니다."
    return None
