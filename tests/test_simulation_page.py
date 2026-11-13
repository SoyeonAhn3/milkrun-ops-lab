from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "app.py")
SIM_PAGE = "pages/simulation.py"


def run_page(page=SIM_PAGE, route=None):
    at = AppTest.from_file(APP, default_timeout=60)
    if route is not None:
        at.query_params["route"] = route
    at.switch_page(page)
    at.run()
    assert not at.exception, at.exception
    return at


def page_text(at):
    """HTML·마크다운·캡션·제목·알림 글과 표 내용을 하나로(사이드바 포함)."""
    kinds = (at.html, at.markdown, at.caption, at.title, at.subheader, at.info, at.warning, at.error, at.success)
    return "\n".join([e.value for kind in kinds for e in kind] + [t.value.to_string() for t in at.table])


def test_simulation_page_opens_with_draft_badge():
    text = page_text(run_page())
    assert "변경안 · 시뮬레이션" in text and "현재 운영 · Baseline" not in text


def click(at, key):
    at.button(key=key).click().run()
    assert not at.exception, at.exception
    return at


def test_s1_button_shows_validated_result():
    at = click(run_page(), "preset_S1")
    text = page_text(at)
    assert "실행 가능 · 최적성 미보장" in text and "저장 가능 · 기록은 Phase 3" in text
    assert "793.16" in text and "13.5% 절감" in text
    assert all(s in text for s in ("S21 R05 → R06", "S22 R05 → R06", "S23 R05 → R06", "R05 운행 제외"))
    assert at.button(key="save").disabled


def test_edit_after_run_shows_stale_result_and_locks_save():
    at = click(run_page(), "preset_S1")
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S01").run()
    at.number_input(key="demand_value").set_value(11).run()
    text = page_text(click(at, "add_op"))
    assert "현재안 미검증" in text and "저장 잠김" in text and "이전 입력(rev 5)의 결과" in text
    assert "S01 물량 10 → 11" in text
    assert "절감" not in text


def test_s2_and_s3_badges():
    assert "실행 가능 여부 미확정" in page_text(click(run_page(), "preset_S2"))
    text = page_text(click(run_page(), "preset_S3"))
    assert "현재 배정·제약에서 불가능" in text and "132" in text


def test_undo_after_s1_shows_v11():
    at = click(click(click(run_page(), "preset_S1"), "undo"), "run")
    text = page_text(at)
    assert "검증 실패" in text and "V11" in text and "R05" in text


def test_choices_only_offer_valid_operations():
    at = run_page()
    at.selectbox(key="sim_from_route").set_value("R03").run()
    assert "R03" not in at.selectbox(key="move_target").options
    at.radio(key="op_kind").set_value("노선 운행 제외").run()
    at.selectbox(key="deactivate_route").set_value("R05").run()
    click(at, "add_op")
    assert "R05" not in at.selectbox(key="deactivate_route").options
    at.radio(key="op_kind").set_value("업체 재배정").run()
    assert "R05" not in at.selectbox(key="move_target").options
    at.radio(key="op_kind").set_value("물량 변경").run()
    assert at.number_input(key="demand_value").proto.max == 120


def test_emptied_source_route_falls_back_without_exception():
    at = run_page(route="R05")
    assert at.selectbox(key="sim_from_route").value == "R05"
    click(at, "preset_S1")  # R05의 업체가 모두 빠진다
    source = at.selectbox(key="sim_from_route")
    assert "R05" not in source.options and source.value == source.options[0]
    assert not at.button(key="add_op").disabled


def test_route_param_preselects_source_route():
    assert run_page(route="R04").selectbox(key="sim_from_route").value == "R04"


def test_baseline_pages_unchanged_after_simulation():
    at = click(run_page(), "preset_S1")
    at.switch_page("pages/overview.py")
    at.run()
    text = page_text(at)
    assert "917.05" in text and "317.05" in text and "현재 운영 · Baseline" in text
    at.query_params["route"] = "R05"
    at.switch_page("pages/route_management.py")
    at.run()
    assert "S23 → S22 → S21" in page_text(at)


def test_draft_survives_page_switch():
    at = click(run_page(), "preset_S1")
    at.switch_page("pages/overview.py")
    at.run()
    at.switch_page(SIM_PAGE)
    at.run()
    text = page_text(at)
    assert "실행 가능 · 최적성 미보장" in text and "R05 운행 제외" in text
