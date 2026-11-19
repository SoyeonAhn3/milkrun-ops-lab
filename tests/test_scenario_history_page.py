from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "app.py")
SIM_PAGE = "pages/simulation.py"
HISTORY_PAGE = "pages/scenario_history.py"
SESSION_NOTE = "저장안은 이 브라우저 세션에만 남습니다. 새로고침하거나 창을 닫으면 사라지니, 남기려면 내려받으세요."
EMPTY_NOTE = "시뮬레이션에서 검증을 통과한 안을 저장하면 여기서 비교할 수 있습니다."


def run_page(page=SIM_PAGE):
    at = AppTest.from_file(APP, default_timeout=60)
    at.switch_page(page)
    at.run()
    assert not at.exception, at.exception
    return at


def page_text(at):
    """HTML·마크다운·캡션·제목·알림 글과 표 내용을 하나로(사이드바 포함)."""
    kinds = (at.html, at.markdown, at.caption, at.title, at.subheader, at.info, at.warning, at.error, at.success)
    return "\n".join([e.value for kind in kinds for e in kind] + [t.value.to_string() for t in at.table])


def click(at, key):
    at.button(key=key).click().run()
    assert not at.exception, at.exception
    return at


def switch(at, page):
    at.switch_page(page)
    at.run()
    assert not at.exception, at.exception
    return at


def save_s1(at):
    """시뮬레이션 화면에서 S1을 실행하고 저장한다."""
    return click(click(at, "preset_S1"), "save")


def test_empty_history_shows_baseline_only():
    text = page_text(run_page(HISTORY_PAGE))
    assert SESSION_NOTE in text and EMPTY_NOTE in text and "917.05" in text and "SC-001" not in text


def test_history_compares_baseline_and_saved_s1():
    at = switch(save_s1(run_page()), HISTORY_PAGE)
    text = page_text(at)
    for phrase in ("SC-001", "R05 운행 제외 · S21·S22·S23 → R06", "793.16", "-123.89 (-13.5%)",
                   "비교 조건: 업체별 수요 같음", "예상 운송비 지수 13.5% 절감", "통과 · 입력 버전 5"):
        assert phrase in text, phrase
    assert EMPTY_NOTE not in text
    assert (at.selectbox(key="hist_ref").value, at.selectbox(key="hist_target").value) == ("Baseline", "SC-001")


def test_same_plan_twice_warns():
    at = switch(save_s1(run_page()), HISTORY_PAGE)
    at.selectbox(key="hist_target").select("Baseline").run()
    assert not at.exception
    text = page_text(at)
    assert "서로 다른 두 안을 고르세요." in text and "-123.89 (-13.5%)" not in text


def test_history_lists_only_chosen_sido():
    at = switch(save_s1(run_page()), HISTORY_PAGE)
    at.selectbox(key="sido_pick").select("gyeonggi").run()
    assert not at.exception
    text = page_text(at)
    assert "SC-001" not in text and EMPTY_NOTE in text and "960.67" in text


def test_history_sido_switch_resets_choices():  # Review Focus 2
    at = save_s1(run_page())
    at.selectbox(key="sido_pick").select("gyeonggi").run()
    at = switch(save_s1(at), HISTORY_PAGE)
    at.selectbox(key="sido_pick").select("seoul").run()
    assert (at.selectbox(key="hist_ref").value, at.selectbox(key="hist_target").value) == ("Baseline", "SC-001")
    at.selectbox(key="sido_pick").select("gyeonggi").run()
    assert not at.exception, at.exception
    assert (at.selectbox(key="hist_ref").value, at.selectbox(key="hist_target").value) == ("Baseline", "SC-002")
    assert "SC-001" not in page_text(at)


def test_sidebar_links_history_page():
    links = [(p.label, p.proto.page) for p in run_page(HISTORY_PAGE).sidebar.get("page_link")]
    assert links == [("운영 현황", "overview"), ("노선 상세", "route_management"), ("시뮬레이션", "simulation"),
                     ("시나리오 기록", "scenario_history")]


def test_reedit_loads_saved_plan_into_simulation():
    at = click(switch(save_s1(run_page()), HISTORY_PAGE), "reedit")
    text = page_text(at)
    assert "변경안 · 시뮬레이션" in text and "실행 가능 · 최적성 미보장" in text and "R05 운행 제외" in text


def add_s01_demand_20(at):
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S01").run()
    at.number_input(key="demand_value").set_value(20).run()
    return click(at, "add_op")


def test_reedit_asks_only_with_unsaved_edits():
    at = switch(add_s01_demand_20(save_s1(run_page())), HISTORY_PAGE)
    at = click(at, "reedit")
    assert "서울의 편집 중인 안을 버리고 SC-001 저장안을 불러올까요? 저장하지 않은 변경 5건이 있습니다." in page_text(at)
    at = click(at, "reedit_cancel")
    assert "불러올까요?" not in page_text(at) and "두 안 비교" in page_text(at)
    assert len(at.session_state["sim_draft_seoul"].operations) == 5   # 취소하면 편집 중인 안이 그대로
    at = click(click(at, "reedit"), "reedit_confirm")
    text = page_text(at)
    assert "S01 물량 10 → 20" not in text and "R05 운행 제외" in text and "실행 가능 · 최적성 미보장" in text


def test_reedit_locked_for_baseline_target():
    at = switch(save_s1(run_page()), HISTORY_PAGE)
    at.selectbox(key="hist_ref").select("SC-001").run()
    at.selectbox(key="hist_target").select("Baseline").run()
    assert not at.exception, at.exception
    assert at.button(key="reedit").disabled and "-123.89" not in page_text(at) and "+123.89 (+15.6%)" in page_text(at)


def test_saved_plan_unchanged_after_reedit_and_edit():
    at = click(switch(save_s1(run_page()), HISTORY_PAGE), "reedit")
    at = switch(at, SIM_PAGE)  # AppTest는 st.switch_page 뒤의 다음 실행을 처음 화면으로 돌린다(브라우저는 이동한 화면)
    at = click(click(at, "undo"), "run")
    assert "검증 실패" in page_text(at)
    assert round(at.session_state.saved_plans[0].plan_kpis["total_cost"], 2) == 793.16


def test_download_buttons_present():
    at = switch(save_s1(run_page()), HISTORY_PAGE)
    assert [b.proto.label for b in at.get("download_button")] == ["비교 CSV 내려받기", "JSON 내려받기"]
