"""AI Analyst 질문 반복과 설정·질문 한도. Streamlit을 쓰지 않는다(평가 스크립트가 화면 없이 부른다)."""
from dataclasses import dataclass
from pathlib import Path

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
