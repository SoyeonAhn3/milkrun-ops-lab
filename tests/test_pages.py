import re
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
    first = load_baseline("seoul")
    first.routes.loc[0, "total_load"] = 999
    assert load_baseline("seoul").routes.loc[0, "total_load"] == 70


def test_route_page_opens_r01_by_default():
    at = run_page(ROUTE_PAGE)
    assert [s.label for s in at.selectbox] == ["시도", "노선 (서울)"]   # 시나리오 선택기 없음
    assert at.selectbox[0].options == ["서울", "경기", "경남"]
    assert at.selectbox[1].options == ["서대문구 · R01", "은평구 · R02", "마포구 · R03", "강서구 · R04 (Capa 위험)",
                                       "양천구 · R05 (저적재)", "구로구 · R06"]
    assert (at.selectbox[0].value, at.selectbox[1].value) == ("seoul", "R01")


def test_route_page_sido_switch_selects_first_route():
    at = run_page(ROUTE_PAGE, route="R05")
    assert (at.selectbox[0].value, at.selectbox[1].value) == ("seoul", "R05")
    for sido, first in (("gyeonggi", "R07"), ("gyeongnam", "R13"), ("seoul", "R01")):
        at.selectbox[0].select(sido).run()
        assert at.selectbox[1].value == first and not at.exception
    at.selectbox[1].select("R03").run()
    assert at.selectbox[1].value == "R03" and at.query_params["route"] == "R03"


def test_route_page_unknown_route_falls_back_to_r01():
    at = run_page(ROUTE_PAGE, route="R99")
    assert (at.selectbox[0].value, at.selectbox[1].value) == ("seoul", "R01")


def test_route_page_route_param_picks_its_sido():
    at = run_page(ROUTE_PAGE, route="R15")
    assert (at.selectbox[0].value, at.selectbox[1].value) == ("gyeongnam", "R15")
    assert "FC 진주시 (가상)" in page_text(at)
    at.selectbox[0].select("seoul").run()
    assert at.selectbox[1].value == "R01" and at.query_params["route"] == "R01"


def test_route_page_fc_label_sits_left_of_address_note():
    at = run_page(ROUTE_PAGE, route="R09")
    row = next(b for b in at.main.children.values()
               if hasattr(b, "children") and any(getattr(c, "type", "") == "selectbox" for c in b.children.values()))
    assert [getattr(c, "label", None) or c.value for c in list(row.children.values())[1:]] == [
        "시도", "노선 (경기)", "FC 의정부시 (가상)", "가상 배치 주소 · 실제 위치 아님", "AI Analyst 열기"]


def test_route_page_follows_sido_chosen_elsewhere():
    at = run_page("pages/overview.py")
    at.selectbox[0].select("gyeonggi").run()
    at.switch_page(ROUTE_PAGE).run()
    assert (at.selectbox[0].value, at.selectbox[1].value) == ("gyeonggi", "R07")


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
                   "서울 양천구 · 차량 V05 · 업체 3곳", "41.7%", "집하 50 / 용량 120", "S23 → S22 → S21",
                   "28.20", "FC 출발~복귀 직선 거리 합", "128.20", "고정비 100 + 거리비 28.20",
                   "1시간 49분", "마감 16:18 − 복귀 14:29 (예상)",
                   "최대 누적 50 ≤ 용량 120", "3곳 모두 상차 가능 시간 안에 상차 시작",
                   "복귀 14:29 ≤ 마감 16:18", "운행 8시간 29분 ≤ 상한 10시간 18분",
                   "기준 계획 전체(6노선·25곳)는 필수 제약 V01~V09와 V11을 모두 통과했습니다.",
                   "차량은 06:07에 S23에 도착하지만 상차 가능 시간이 12:06부터라 6시간 0분을 기다립니다.",
                   "업체 한 곳 상차에는 45분이 걸립니다.",
                   "FC 복귀 (예상) 14:29 · FC 마감 16:18 · 마감 여유 1시간 49분 · 대기 합계 6시간 0분 · 상차 1곳당 45분",
                   "Solomon C101 80곳 · 시도 3곳", "baseline-v1 · demo-v1 · cost-v1"):
        assert phrase in text, phrase
    assert (at.toggle[0].label, at.toggle[0].value) == ("주변 다른 노선 업체 보기", True)
    assert [b.key for b in at.button] == ["ai_toggle"] and "시뮬레이션 · Phase 2" not in text
    assert [(p.label, p.proto.page, p.proto.query_string) for p in at.main.get("page_link")] == [
        ("이 노선 시뮬레이션", "simulation", "route=R05")]
    assert ("시나리오 기록", "scenario_history") in [(p.label, p.proto.page) for p in at.sidebar.get("page_link")]
    assert "Phase 3" not in text


def test_sidebar_app_name_above_menu():
    # Streamlit 기본 메뉴 위에는 글을 넣을 수 없어 메뉴를 숨기고, 앱 이름 → 메뉴 링크 → 데이터 기준 순으로 직접 그린다
    sidebar = list(run_page(ROUTE_PAGE).sidebar.children.values())
    assert "MilkRun Ops Lab" in sidebar[0].value and "밀크런 운영 개선 시뮬레이터" in sidebar[0].value
    assert [(e.label, e.proto.page) for e in sidebar[1:5]] == [("운영 현황", "overview"),
                                                               ("노선 상세", "route_management"),
                                                               ("시뮬레이션", "simulation"),
                                                               ("시나리오 기록", "scenario_history")]
    assert "Solomon C101 80곳 · 시도 3곳" in sidebar[5].value
    assert "Phase" not in sidebar[5].value


def test_icons_survive_html_sanitizer():
    # st.html은 DOMPurify html 프로필로 거르므로 <svg>가 지워진다. 아이콘은 SVG 데이터 이미지로 넣는다
    html = "\n".join(h.value for h in run_page(ROUTE_PAGE, route="R05").html)
    assert "<svg" not in html
    assert html.count('src="data:image/svg+xml;base64,') >= 6   # Baseline 자물쇠, 저적재, 제약 4개


ROWS = ["R01 서울 서대문구 정상 58.3% · 70 5 42.42 142.42 14:33 1시간 45분",
        "R02 서울 은평구 정상 66.7% · 80 5 46.39 146.39 12:11 4시간 7분",
        "R03 서울 마포구 정상 66.7% · 80 4 84.05 184.05 12:34 3시간 44분",
        "R04 서울 강서구 Capa 위험 100.0% · 120 5 83.86 183.86 10:27 5시간 51분",
        "R05 서울 양천구 저적재 41.7% · 50 3 28.20 128.20 14:29 1시간 49분",
        "R06 서울 구로구 정상 50.0% · 60 3 32.13 132.13 08:31 7시간 47분"]


def plain(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_app_opens_overview_first():
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception and "운영 현황" in page_text(at)
    assert [s.label for s in at.selectbox] == ["시도"]      # 시나리오 선택기 없음
    assert at.selectbox[0].value == "seoul" and "FC 영등포구 (가상)" in page_text(at)


def test_overview_switches_sido():
    at = run_page("pages/overview.py")
    assert at.selectbox[0].label == "시도" and at.selectbox[0].options == ["서울", "경기", "경남"]
    at.selectbox[0].select("gyeonggi").run()
    text = page_text(at)
    assert "FC 의정부시 (가상)" in text and "960.67" in text and "917.05" not in text
    links = [p.proto.query_string for p in at.main.get("page_link")]
    assert "route=R07" in links and "route=R01" not in links


def test_overview_cards_risks_and_notes():
    at = run_page("pages/overview.py")
    text = page_text(at)
    for phrase in (NOTICE, "현재 운영 · Baseline", "운행 노선 · 차량", "차량 1대당 노선 1개", "누락 0 · 중복 0",
                   "63.9%", "집하 460 / 용량 720", "317.05", "917.05", "비용 지수 · 고정비 600 + 거리비 317.05",
                   "적재 120 / 용량 120. 추가 물량 여유가 없습니다. 용량 초과(제약 위반)는 아닙니다.",
                   "적재 50 / 용량 120. 다른 노선과 통합을 검토할 만합니다.",
                   "FC 마감 임박", "여유 7분 30초 이하", "가장 작은 여유는 R01의 1시간 45분입니다.",
                   "적재율 막대 기준: 저적재 50% 미만 · Capa 위험 90% 이상 · (예상) = 모델 계산값 · 시각은 가상 시각",
                   "R06의 50.0%는 저적재 기준(50% 미만)에 들지 않아 정상입니다."):
        assert phrase in text, phrase
    assert [b.key for b in at.button] == ["ai_toggle"] and "시뮬레이션 시작 · Phase 2" not in text


def test_overview_route_rows_in_order():
    texts = [plain(h.value) for h in run_page("pages/overview.py").html]
    positions = [next(i for i, t in enumerate(texts) if row in t) for row in ROWS]
    assert positions == sorted(positions)


def test_overview_links_open_each_route():
    links = [(p.label, p.proto.page, p.proto.query_string) for p in run_page("pages/overview.py").main.get("page_link")]
    assert links == [("노선 상세 보기 →", "route_management", "route=R04"),
                     ("노선 상세 보기 →", "route_management", "route=R05")] +                     [("상세 보기", "route_management", f"route=R0{i}") for i in range(1, 7)] +                     [("시뮬레이션 시작", "simulation", "")]
