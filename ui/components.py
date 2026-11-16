"""여러 화면이 함께 쓰는 제목·배지·안내 문구·KPI 카드·적재율 막대·상태 이름. 색과 모양은 시안을 따른다."""
import base64
from typing import Sequence

import pandas as pd
import streamlit as st

from core.data_loader import Sido
from ui.baseline_data import load_sidos

ACCENT = "#256abf"
INK, SUB_INK, MUTED_INK, DISABLED_INK = "#1a1a19", "#3a3936", "#52514e", "#8a8984"
BORDER = "#e4e3de"
FONT = "'Noto Sans KR', sans-serif"

NOTICE = ("공개 벤치마크(Solomon C101)를 가공한 가상 운영입니다. 거리·비용은 실제 km·원이 아닌 모델 단위"
          "(거리 단위·비용 지수)이고, 시각은 벤치마크 하루를 06:00~16:18로 환산한 가상 시각입니다"
          "(1 시간 단위 = 30초). 모든 차량은 06:00에 FC를 출발한다고 가정합니다.")

CAPACITY_RISK, UNDERLOADED, DEADLINE_ALERT, NORMAL = "Capa 위험", "저적재", "마감 임박", "정상"
BASELINE_BADGE, DRAFT_BADGE = "현재 운영 · Baseline", "변경안 · 시뮬레이션"
SIM_PAGE = "pages/simulation.py"
# 적재 구간 → (막대 바탕, 막대 색)
BAR_COLORS = {"NORMAL": ("#dbe6f5", ACCENT), "CAPACITY_RISK": ("#f7dada", "#d03b3b"), "UNDERLOADED": ("#fcefcc", "#fab219")}
LOAD_BAND_STATUS = {"CAPACITY_RISK": CAPACITY_RISK, "UNDERLOADED": UNDERLOADED}


def svg_icon(paths: str, color: str, size: int = 13) -> str:
    """선 아이콘. st.html은 DOMPurify html 프로필로 걸러 <svg>를 지우므로 SVG 데이터 이미지로 넣는다."""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>')
    return (f'<img src="data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}" width="{size}" '
            f'height="{size}" alt="" style="flex:none">')


# 아이콘 모양(SVG path)
ALERT = ('<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"></path>'
         '<path d="M12 9v4"></path><path d="M12 17h.01"></path>')
ARROW_DOWN = '<path d="M12 5v14"></path><path d="m19 12-7 7-7-7"></path>'
CLOCK = '<circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3 2"></path>'
LOCK = '<rect x="5" y="11" width="14" height="10" rx="2"></rect><path d="M8 11V7a4 4 0 0 1 8 0v4"></path>'
FLASK = '<path d="M9 3h6"></path><path d="M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3"></path>'
CHECK = '<path d="M20 6 9 17l-5-5"></path>'
CROSS = '<path d="M18 6 6 18"></path><path d="m6 6 12 12"></path>'

# 상태 → (배경, 글자색, 아이콘 모양)
STATUS_STYLES = {
    CAPACITY_RISK: ("#fbeaea", "#9b2626", ALERT),
    UNDERLOADED: ("#fdf2d6", "#6e4a00", ARROW_DOWN),
    DEADLINE_ALERT: ("#fbeaea", "#9b2626", CLOCK),
}


def route_statuses(route: pd.Series) -> list[str]:
    """Capa 위험 → 저적재 → 마감 임박 순. 정상이면 빈 목록."""
    statuses = [LOAD_BAND_STATUS[route.load_band]] if route.load_band in LOAD_BAND_STATUS else []
    return statuses + [DEADLINE_ALERT] if route.deadline_alert else statuses


def status_badges(statuses: list[str]) -> str:
    if not statuses:
        return (f'<span style="display:inline-flex;padding:2px 10px;border-radius:999px;background:#efefec;'
                f'color:#45464a;font-size:12px;white-space:nowrap">{NORMAL}</span>')
    return " ".join(
        f'<span style="display:inline-flex;align-items:center;gap:5px;padding:2px 10px;border-radius:999px;'
        f'background:{bg};color:{fg};font-size:12px;font-weight:600;white-space:nowrap">{svg_icon(icon, fg)}{status}</span>'
        for status in statuses for bg, fg, icon in [STATUS_STYLES[status]])


def page_title(title: str, badge: str = BASELINE_BADGE, icon: str = LOCK) -> None:
    """글자 폭만 차지해 가로 묶음 안에서 옆 요소가 바로 붙는다."""
    st.html(
        f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:12px;font-family:{FONT};color:{INK}">'
        f'<h1 style="margin:0;padding:0;font-size:28px;font-weight:700;letter-spacing:-0.02em">{title}</h1>'
        f'<span style="display:inline-flex;align-items:center;gap:6px;padding:4px 12px;border-radius:999px;'
        f'background:#e7eef8;color:#1c4f8f;font-size:13px;font-weight:600">{svg_icon(icon, "#1c4f8f", 14)}{badge}</span></div>', width="content")


def notice() -> None:
    st.html(f'<p style="margin:0;font-family:{FONT};font-size:13px;line-height:1.6;color:{MUTED_INK};'
            f'max-width:880px">{NOTICE}</p>')


def kpi_cards(cards: Sequence[tuple[str, str, str]]) -> None:
    """(이름, 값, 아래 설명) 카드를 한 줄에. 값에는 단위 같은 작은 글자를 HTML로 붙일 수 있다."""
    st.html(
        f'<div style="display:flex;flex-wrap:wrap;gap:12px;font-family:{FONT};color:{INK}">'
        + "".join(
            f'<div style="flex:1 1 140px;min-width:0;background:#ffffff;border:1px solid {BORDER};border-radius:10px;'
            f'padding:14px 16px"><div style="font-size:13px;color:{MUTED_INK}">{name}</div>'
            f'<div style="font-size:26px;font-weight:600;margin-top:4px">{value}</div>'
            f'<div style="font-size:12px;color:#6b6a66;margin-top:4px">{sub}</div></div>'
            for name, value, sub in cards)
        + "</div>")


def load_bar(load_band: str, utilization_pct: float) -> str:
    """적재율 막대. 100%를 넘으면 가득 찬 막대로 그린다."""
    track, fill = BAR_COLORS[load_band]
    return (f'<div style="flex:1 1 auto;height:8px;border-radius:999px;background:{track};overflow:hidden">'
            f'<div style="height:8px;width:{min(utilization_pct, 100):.1f}%;border-radius:999px;'
            f'background:{fill}"></div></div>')


def unit(text: str) -> str:
    """KPI 값 뒤에 붙는 작은 단위 글자."""
    return f'<span style="font-size:13px;font-weight:500;color:{MUTED_INK}"> {text}</span>'


def sidebar(versions: Sequence[str]) -> None:
    """공통 사이드바: 앱 이름, 메뉴 링크, 앞으로 생길 메뉴(회색, 누를 수 없음), 데이터 기준.

    app.py가 아니라 각 화면이 부른다. AppTest는 switch_page 뒤에 진입점이 그린 사이드바를 버리기 때문이다.
    Streamlit 기본 메뉴 위에는 글을 넣을 수 없어 기본 메뉴는 숨기고(app.py) 메뉴 링크를 여기서 그린다.
    """
    st.sidebar.html(
        f'<div style="font-family:{FONT};padding:0 8px;line-height:1.6;color:{MUTED_INK}">'
        f'<div style="font-size:17px;font-weight:700;color:{INK}">MilkRun Ops Lab</div>'
        f'<div style="font-size:12px">밀크런 운영 개선 시뮬레이터</div></div>')
    st.sidebar.page_link("pages/overview.py", label="운영 현황", icon=":material/dashboard:")
    st.sidebar.page_link("pages/route_management.py", label="노선 상세", icon=":material/route:")
    st.sidebar.page_link(SIM_PAGE, label="시뮬레이션", icon=":material/science:")
    item = ('<div aria-disabled="true" style="display:flex;align-items:center;gap:10px;min-height:40px;'
            f'padding:0 8px;color:{DISABLED_INK};font-size:14px">{{icon}}{{label}}</div>')
    st.sidebar.html(
        f'<div style="font-family:{FONT}">'
        + item.format(icon=svg_icon(CLOCK, DISABLED_INK, 18), label="시나리오 기록 · Phase 3")
        + f'<div style="margin-top:28px;padding:0 8px;font-size:12px;line-height:1.6;color:{MUTED_INK}">'
        f'데이터 기준<br>Solomon C101 {sum(len(s.customers) for s in load_sidos())}곳 · 시도 {len(load_sidos())}곳<br>'
        f'{" · ".join(versions)}</div></div>')


def sido_select(clear: Sequence[str] = ()) -> Sido:
    """시도 선택 상자와 FC 표시. 제목과 같은 가로 묶음 안에서 부른다.

    고른 시도는 위젯과 별도의 세션 키 sido에 둔다. Streamlit은 그 화면에 그려지지 않은 위젯의 세션 값을 지우므로
    화면끼리 이어지려면 위젯 키(sido_pick)를 매번 sido에서 채운다. 바꾸면 clear의 세션 키(이전 시도의 선택 상자 값)를 지운다.
    """
    sidos = {s.key: s for s in load_sidos()}
    st.session_state.setdefault("sido", next(iter(sidos)))
    st.session_state.sido_pick = st.session_state.sido

    def changed() -> None:
        st.session_state.sido = st.session_state.sido_pick
        for key in clear:
            st.session_state.pop(key, None)

    key = st.selectbox("시도", list(sidos), key="sido_pick", format_func=lambda k: sidos[k].name, on_change=changed,
                       width=120)
    st.caption(f"FC {sidos[key].fc_sigungu} (가상)", width="content")
    return sidos[key]


def section_header(title: str, note: str = "", aside: str = "") -> None:
    """칸 제목. note는 제목 옆 작은 글, aside는 오른쪽 설명."""
    note_html = f' <span style="font-weight:400;color:{MUTED_INK};font-size:12px">{note}</span>' if note else ""
    aside_html = f'<span style="font-size:12px;color:{MUTED_INK}">{aside}</span>' if aside else ""
    st.html(f'<div style="display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:8px;'
            f'font-family:{FONT};color:{INK}"><h3 style="margin:0;padding:0;font-size:15px;font-weight:600">'
            f'{title}{note_html}</h3>{aside_html}</div>')
