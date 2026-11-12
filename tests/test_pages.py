from pathlib import Path

from streamlit.testing.v1 import AppTest

from ui.baseline_data import load_baseline
from ui.components import NOTICE

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "app.py")
ROUTE_PAGE = "pages/route_management.py"


def run_page(page, route=None):
    at = AppTest.from_file(APP, default_timeout=30)
    if route is not None:
        at.query_params["route"] = route
    at.switch_page(page)
    at.run()
    assert not at.exception, at.exception
    return at


def page_text(at):
    """HTML·마크다운·캡션·제목 글을 하나로(사이드바 포함)."""
    return "\n".join(e.value for kind in (at.html, at.markdown, at.caption, at.title, at.subheader) for e in kind)


def test_load_baseline_returns_copies():
    first = load_baseline()
    first.routes.loc[0, "total_load"] = 999
    assert load_baseline().routes.loc[0, "total_load"] == 70


def test_route_page_opens_r01_by_default():
    at = run_page(ROUTE_PAGE)
    assert [s.label for s in at.selectbox] == ["지역", "노선 (서울)"]   # 시나리오 선택기 없음
    assert at.selectbox[0].options == ["서울", "경기", "인천"]
    assert at.selectbox[1].options == ["마포구 · R01", "강서구 · R04 (Capa 위험)"]
    assert (at.selectbox[0].value, at.selectbox[1].value) == ("서울", "R01")


def test_route_page_region_switch_selects_first_route():
    at = run_page(ROUTE_PAGE, route="R05")
    assert (at.selectbox[0].value, at.selectbox[1].value) == ("경기", "R05")
    assert at.selectbox[1].options == ["고양시 · R02", "파주시 · R03", "김포시 · R05 (저적재)"]
    for region, first in (("서울", "R01"), ("인천", "R06"), ("경기", "R02")):
        at.selectbox[0].select(region).run()
        assert at.selectbox[1].value == first and not at.exception
    at.selectbox[1].select("R03").run()
    assert at.selectbox[1].value == "R03" and at.query_params["route"] == "R03"


def test_route_page_unknown_route_falls_back_to_r01():
    assert run_page(ROUTE_PAGE, route="R99").selectbox[1].value == "R01"


def test_route_page_every_route_renders():
    for rid in ("R01", "R02", "R03", "R04", "R05", "R06"):
        at = run_page(ROUTE_PAGE, route=rid)
        assert at.selectbox[1].value == rid and len(at.get("plotly_chart")) == 2
        assert ("기다립니다" in page_text(at)) == (rid in {"R01", "R02", "R03", "R05"})


def test_route_page_r05_supplier_table():
    df = run_page(ROUTE_PAGE, route="R05").dataframe[0].value
    assert list(df.columns) == ["순서", "업체", "수요", "상차 가능 시간", "도착 (예상)", "상차 시작 (예상)",
                                "대기", "상차 시작 여유", "누적 적재"]
    assert df.values.tolist() == [
        [1, "S23", 10, "12:06–12:29", "06:07", "12:06", "6시간 0분", "23분", 10],
        [2, "S22", 20, "12:46–13:22", "12:53", "12:53", "0분", "29분", 30],
        [3, "S21", 20, "13:37–14:03", "13:39", "13:39", "0분", "24분", 50]]


def test_route_page_r05_cards_constraints_and_notes():
    at = run_page(ROUTE_PAGE, route="R05")
    text = page_text(at)
    for phrase in (NOTICE, "현재 운영 · Baseline", "가상 배치 주소 · 실제 위치 아님",
                   "경기 김포시 · 차량 V05 · 업체 3곳", "41.7%", "집하 50 / 용량 120", "S23 → S22 → S21",
                   "28.20", "FC 출발~복귀 직선 거리 합", "128.20", "고정비 100 + 거리비 28.20",
                   "1시간 49분", "마감 16:18 − 복귀 14:29 (예상)",
                   "최대 누적 50 ≤ 용량 120", "3곳 모두 상차 가능 시간 안에 상차 시작",
                   "복귀 14:29 ≤ 마감 16:18", "운행 8시간 29분 ≤ 상한 10시간 18분",
                   "기준 계획 전체(6노선·25곳)는 필수 제약 V01~V09를 모두 통과했습니다.",
                   "차량은 06:07에 S23에 도착하지만 상차 가능 시간이 12:06부터라 6시간 0분을 기다립니다.",
                   "업체 한 곳 상차에는 45분이 걸립니다.",
                   "FC 복귀 (예상) 14:29 · FC 마감 16:18 · 마감 여유 1시간 49분 · 대기 합계 6시간 0분 · 상차 1곳당 45분",
                   "시뮬레이션 · Phase 2", "시나리오 기록 · Phase 3", "Solomon C101 앞 25곳", "baseline-v1 · demo-v1 · cost-v1"):
        assert phrase in text, phrase
    assert (at.toggle[0].label, at.toggle[0].value) == ("주변 다른 노선 업체 보기", True)
    assert [(b.label, b.disabled) for b in at.button] == [("이 노선 시뮬레이션 · Phase 2", True)]


def test_icons_survive_html_sanitizer():
    # st.html은 DOMPurify html 프로필로 거르므로 <svg>가 지워진다. 아이콘은 SVG 데이터 이미지로 넣는다
    html = "\n".join(h.value for h in run_page(ROUTE_PAGE, route="R05").html)
    assert "<svg" not in html
    assert html.count('src="data:image/svg+xml;base64,') >= 7   # Baseline 자물쇠, 저적재, 제약 4개, 메뉴 2개
