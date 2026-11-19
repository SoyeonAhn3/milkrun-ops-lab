from pathlib import Path

from streamlit.runtime.state.common import TESTING_KEY
from streamlit.testing.v1 import AppTest

from core.data_loader import load_rules
from core.reassignment import ChangeDemand
from core.simulation import load_simulation_base

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "app.py")
SIM_PAGE = "pages/simulation.py"
DEMO = ROOT / "data/demo/seoul"
RULES = load_rules(ROOT / "data/config/operational_rules.json")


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
    assert "실행 가능 · 최적성 미보장" in text and "저장 가능" in text and "기록은 Phase 3" not in text
    assert "793.16" in text and "13.5% 절감" in text
    assert all(s in text for s in ("S21 R05 → R06", "S22 R05 → R06", "S23 R05 → R06", "R05 운행 제외"))
    assert at.button(key="save").label == "저장" and not at.button(key="save").disabled



def test_changed_demand_result_shows_demand_condition_and_conditional_saving():
    at = click(run_page(), "preset_S1")
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S01").run()
    at.number_input(key="demand_value").set_value(20).run()
    text = page_text(click(click(at, "add_op"), "run"))
    assert "수요 조건이 다름: S01 10 → 20" in text
    assert "변경된 물량 조건에 맞춰 배차를 조정한 결과, 기존 운영 대비 예상비용 13.5% 절감" in text


def test_save_s1_marks_saved_and_locks_until_next_edit():
    at = click(run_page(), "preset_S1")
    at.text_input(key="save_name").set_value("R05 제거").run()
    at = click(at, "save")
    assert at.button(key="save").label == "저장됨 · SC-001" and at.button(key="save").disabled
    assert "저장됨 · SC-001" in page_text(at)
    assert at.session_state.saved_plans[0].name == "R05 제거"
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S01").run()
    at.number_input(key="demand_value").set_value(20).run()
    at = click(at, "add_op")
    assert at.button(key="save").label == "저장" and at.button(key="save").disabled and "저장 잠김" in page_text(at)
    at = click(at, "run")
    assert at.button(key="save").label == "저장" and not at.button(key="save").disabled


def test_blank_name_uses_plan_id():  # Review Focus 3
    at = click(run_page(), "preset_S1")
    at.text_input(key="save_name").set_value("   ").run()
    assert click(at, "save").session_state.saved_plans[0].name == "SC-001"


def test_save_numbers_run_across_sidos():
    at = click(click(run_page(), "preset_S1"), "save")
    at.selectbox(key="sido_pick").select("gyeonggi").run()
    at = click(click(at, "preset_S1"), "save")
    saved = at.session_state.saved_plans
    assert [(p.plan_id, p.sido_key) for p in saved] == [("SC-001", "seoul"), ("SC-002", "gyeonggi")]
    assert at.button(key="save").label == "저장됨 · SC-002"


def test_saving_does_not_change_baseline_pages():  # 기획서 §11.1-17
    at = click(click(run_page(), "preset_S1"), "save")
    at.switch_page("pages/overview.py")
    at.run()
    text = page_text(at)
    assert "917.05" in text and "317.05" in text and "현재 운영 · Baseline" in text

def test_edit_after_run_shows_stale_result_and_locks_save():
    at = click(run_page(), "preset_S1")
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S01").run()
    at.number_input(key="demand_value").set_value(11).run()
    text = page_text(click(at, "add_op"))
    assert "현재안 미검증" in text and "저장 잠김" in text and "이전 입력의 결과 · 현재안 미검증" in text
    assert "S01 물량 10 → 11" in text
    assert "절감" not in text
    # 이전 입력의 결과에 검증 통과 문구를 붙이지 않는다(설계 2절 실패 조건)
    assert "최적성 미보장" not in text and "비교 조건(이전 입력)" in text and "예상 현재안 미검증" in text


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
    assert not any(o.startswith("R03 ") for o in at.selectbox(key="move_target").options)
    at.radio(key="op_kind").set_value("노선 운행 제외").run()
    at.selectbox(key="deactivate_route").set_value("R05").run()
    click(at, "add_op")
    assert not any(o.startswith("R05 ") for o in at.selectbox(key="deactivate_route").options)
    at.radio(key="op_kind").set_value("업체 재배정").run()
    assert not any(o.startswith("R05 ") for o in at.selectbox(key="move_target").options)
    at.radio(key="op_kind").set_value("물량 변경").run()
    assert at.number_input(key="demand_value").proto.max == 120


def test_emptied_source_route_falls_back_without_exception():
    at = run_page(route="R05")
    assert at.selectbox(key="sim_from_route").value == "R05"
    click(at, "preset_S1")  # R05의 업체가 모두 빠진다
    source = at.selectbox(key="sim_from_route")
    assert not any(o.startswith("R05 ") for o in source.options) and source.options[0].startswith(source.value + " ")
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


def test_source_and_target_options_show_region_load_and_room():
    at = run_page(route="R04")
    assert "R04 · 서울 강서구 · 100.0% Capa 위험" in at.selectbox(key="sim_from_route").options
    assert "S13 · 물량 30" in at.selectbox(key="move_supplier").options
    assert any(o.startswith("R05 · 서울 양천구 · 여유 70") for o in at.selectbox(key="move_target").options)


def test_distance_hint_before_run():
    at = run_page(route="R04")
    at.selectbox(key="move_supplier").set_value("S13").run()
    at.selectbox(key="move_target").set_value("R05").run()
    text = page_text(at)
    assert "S13에서 R05의 가장 가까운 업체" in text and "실행 전 가늠값" in text


def test_s1_shows_route_deltas_risks_and_detour():
    text = page_text(click(run_page(), "preset_S1"))
    for phrase in ("해소된 위험", "R05 저적재", "새로 생긴 위험", "R06 Capa 위험", "동선 확인 필요", "1.13배", "운행 제외"):
        assert phrase in text, phrase
    assert "rev" not in text
    # 시뮬레이션 화면은 기존·예상으로 부른다(Baseline·현재안 대신)
    assert "점선 기존 · 실선 예상" in text and "기존 ⇒ 예상" in text and "Baseline" not in text


def test_map_and_timelines_render():
    at = click(run_page(), "preset_S1")
    assert len(at.get("plotly_chart")) >= 3   # 경로도 + R06 전후 타임라인


def test_removed_supplier_stays_struck_through():
    at = run_page(route="R04")
    at.selectbox(key="move_supplier").set_value("S13").run()
    at.selectbox(key="move_target").set_value("R05").run()
    html = "\n".join(h.value for h in click(at, "add_op").html)
    assert "line-through" in html and "(S13)" in html


def send_label(at, key, label):
    """브라우저처럼 선택 상자 값을 보이는 글자 그대로 보낸다(지금 선택지에 없는 예전 글자도)."""
    box = at.selectbox(key=key)
    box.options.append(label)
    at.session_state[TESTING_KEY][box.id] = lambda _value: label


def shown_label(at, key, sid):
    return next(o for o in at.selectbox(key=key).options if o.split(" · ")[0] == sid)


def change_s23_demand_to_20(at):
    """물량 변경으로 S23 10 → 20을 더한다. 브라우저는 더하기 전에 보이던 S23 선택지 글자를 계속 보낸다."""
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S23").run()
    held = shown_label(at, "demand_supplier", "S23")
    at.number_input(key="demand_value").set_value(20).run()
    click(at, "add_op")
    send_label(at, "demand_supplier", held)


def test_sido_switch_right_after_demand_change_has_no_error():
    at = run_page()
    change_s23_demand_to_20(at)
    at.selectbox(key="sido_pick").select("gyeonggi").run()
    assert not at.exception, at.exception
    assert at.selectbox(key="sido_pick").value == "gyeonggi"


def test_demand_typed_right_after_demand_change_is_kept():
    at = run_page()
    change_s23_demand_to_20(at)
    at.number_input(key="demand_value").set_value(30)
    click(at, "add_op")
    assert at.session_state["sim_draft_seoul"].operations[-1] == ChangeDemand("S23", 30)


def test_stale_option_labels_from_browser_map_back_to_ids():
    # 물량·적재율이 바뀌면 브라우저가 들고 있던 예전 글자가 새 선택지에 없어 Streamlit은 그 글자를 그대로
    # 값으로 준다(selectbox deserialize). 화면은 그 값을 ID로 되돌려 써야 한다
    at = run_page(route="R04")
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S23").run()
    at.number_input(key="demand_value").set_value(20).run()
    click(at, "add_op")
    send_label(at, "demand_supplier", "S23 · 물량 10")
    at.run()
    assert not at.exception, at.exception
    assert at.selectbox(key="demand_supplier").value == "S23"
    at.radio(key="op_kind").set_value("업체 재배정").run()
    send_label(at, "sim_from_route", "R04 · 서울 강서구 · 99.9% Capa 위험")
    send_label(at, "move_target", "R05 · 서울 양천구 · 여유 1")
    at.run()
    assert not at.exception, at.exception
    assert at.selectbox(key="sim_from_route").value == "R04" and at.selectbox(key="move_target").value == "R05"


def test_buttons_act_on_latest_draft_in_session():
    # 다시 그리기가 끊기면 이전 화면에서 등록한 콜백이 불린다. 콜백은 그때의 Draft가 아니라 세션의 Draft를 써야 한다
    at = run_page(route="R04")
    click(at, "add_op")  # 첫 조작으로 실행 버튼을 켠다
    draft = at.session_state["sim_draft_seoul"]
    at.session_state["sim_draft_seoul"] = draft.add(ChangeDemand("S01", 11), load_simulation_base(DEMO, RULES))
    text = page_text(click(at, "run"))
    assert len(at.session_state["sim_draft_seoul"].operations) == 2 and "S01 물량 10 → 11" in text


def test_demand_input_follows_preset_demand():
    at = run_page()
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S15").run()
    assert at.number_input(key="demand_value").value == 40
    click(at, "preset_S3")  # S15 물량이 52가 된다
    assert at.number_input(key="demand_value").value == 52


def test_preset_labels_follow_sido():
    at = run_page()
    assert [b.label for b in at.button if b.key.startswith("preset_")] == ["S1 R05 제거", "S2 S15 이동", "S3 S15 물량 +30%"]
    at.selectbox(key="sido_pick").select("gyeonggi").run()
    assert [b.label for b in at.button if b.key.startswith("preset_")] == ["S1 R11 제거", "S2 S31 이동", "S3 S33 물량 +30%"]


def test_each_sido_keeps_its_own_draft():
    at = click(run_page(), "preset_S1")
    at.selectbox(key="sido_pick").select("gyeongnam").run()
    assert "현재안 미검증" in page_text(at) and "아직 변경이 없습니다." in page_text(at)
    click(at, "preset_S2")
    assert "실행 가능 여부 미확정" in page_text(at)
    at.selectbox(key="sido_pick").select("seoul").run()
    assert "793.16" in page_text(at) and len(at.session_state["sim_draft_gyeongnam"].operations) == 1


def test_route_param_from_other_sido_and_manual_switch():
    at = run_page(route="R09")
    assert (at.selectbox(key="sido_pick").value, at.selectbox(key="sim_from_route").value) == ("gyeonggi", "R09")
    at.selectbox(key="sido_pick").select("seoul").run()
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.radio(key="op_kind").set_value("업체 재배정").run()
    assert at.selectbox(key="sido_pick").value == "seoul" and at.selectbox(key="sim_from_route").value == "R01"


def test_stale_choices_reset_on_sido_switch():
    at = run_page()
    at.radio(key="op_kind").set_value("물량 변경").run()
    at.selectbox(key="demand_supplier").set_value("S15").run()
    at.selectbox(key="sido_pick").select("gyeongnam").run()
    assert not at.exception
    gyeongnam = load_simulation_base(ROOT / "data/demo/gyeongnam", RULES)
    sid = at.selectbox(key="demand_supplier").value
    assert sid in gyeongnam.suppliers
    assert at.number_input(key="demand_value").value == gyeongnam.suppliers[sid].base_demand
