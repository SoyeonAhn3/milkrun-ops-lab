"""시간 단위를 화면용 가상 시각 글자로 바꾼다. 계산·저장은 시간 단위 그대로이고 이 파일은 표시만 한다."""
import math

from core.data_loader import OperationRules


def _minutes(dt: float, rules: OperationRules) -> int:
    """시간 단위 길이를 분으로. 0.5분은 올린다(Python round의 짝수 반올림을 쓰지 않음)."""
    return math.floor(dt * rules.display_seconds_per_time_unit / 60 + 0.5)


def to_clock(t: float, rules: OperationRules) -> str:
    hours, minutes = map(int, rules.display_clock_start.split(":"))
    total = hours * 60 + minutes + _minutes(t, rules)
    return f"{total // 60:02d}:{total % 60:02d}"


def to_duration(dt: float, rules: OperationRules) -> str:
    """시간 길이. 음수(마감·상차 시작 여유 초과)는 앞에 −를 붙인다."""
    total = _minutes(abs(dt), rules)
    hours, minutes = divmod(total, 60)
    sign = "−" if dt < 0 and total else ""
    return f"{sign}{hours}시간 {minutes}분" if hours else f"{sign}{minutes}분"


def to_exact_duration(dt: float, rules: OperationRules) -> str:
    """기준값 표기. 반올림하지 않고 초까지 보인다(예: 15 → 7분 30초)."""
    minutes, seconds = divmod(round(dt * rules.display_seconds_per_time_unit), 60)
    hours, minutes = divmod(minutes, 60)
    return " ".join(f"{v}{unit}" for v, unit in ((hours, "시간"), (minutes, "분"), (seconds, "초")) if v)


def to_clock_range(start: float, end: float, rules: OperationRules) -> str:
    return f"{to_clock(start, rules)}–{to_clock(end, rules)}"
