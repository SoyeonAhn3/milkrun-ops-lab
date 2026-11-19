"""시나리오 기록(Scenario History): 고른 시도의 Baseline과 이 세션의 저장안을 목록으로 보고 두 안을 숫자 표로 비교한다.

저장안은 시뮬레이션 화면이 세션 saved_plans에 둔 것뿐이다(새로고침하면 사라진다). 계산은 core.scenarios만 부른다.
비교 대상 저장안을 그 시도의 Draft로 불러와 다시 편집하고(저장하지 않은 편집이 있으면 화면 안 확인 상자),
비교를 CSV·JSON으로 내려받는다. 다시 편집 버튼은 st.switch_page를 본문에서 부르려고 콜백 없이 처리한다.
AI 패널은 본문이 st.stop()으로 끝나도 그려지도록 본문보다 먼저 그린다.
"""
import streamlit as st

from ai.tools import AIContext
from core.scenarios import (BASELINE_ID, EXPORT_NOTE, PlanSnapshot, baseline_snapshot, compare_snapshots,
                            comparison_csv, comparison_json, comparison_table, conditions_text, demand_text,
                            draft_from_snapshot, has_unsaved_edits, outcome_text, plan_label, plan_list, reference_name)
from core.simulation import Draft
from ui.ai_panel import ai_columns, ai_panel, ai_toggle
from ui.baseline_data import load_simulation_base
from ui.components import CLOCK, SIM_PAGE, page_title, section_header, sidebar, sido_select

SESSION_NOTE = "저장안은 이 브라우저 세션에만 남습니다. 새로고침하거나 창을 닫으면 사라지니, 남기려면 내려받으세요."
EMPTY_NOTE = "시뮬레이션에서 검증을 통과한 안을 저장하면 여기서 비교할 수 있습니다."

with st.container(horizontal=True, vertical_alignment="center", gap="small"):
    page_title("시나리오 기록", "저장안 · 이 세션", CLOCK)
    sido = sido_select(clear=("hist_ref", "hist_target", "reedit_pending"))
    st.caption(f"FC {sido.fc_sigungu} (가상)", width="content")
    ai_toggle()
base = load_simulation_base(sido.key)
sidebar(base.baseline.versions)
baseline = baseline_snapshot(base, sido.key)
all_saved = st.session_state.get("saved_plans", [])
saved = [p for p in all_saved if p.sido_key == sido.key]
plans = {BASELINE_ID: baseline, **{p.plan_id: p for p in saved}}
if saved:
    # 세션 값이 지금 선택지에 없으면(다른 시도의 저장안 등) 기본값: 기준 Baseline, 대상 가장 최근 저장안
    for key, default in (("hist_ref", BASELINE_ID), ("hist_target", saved[-1].plan_id)):
        if st.session_state.get(key) not in plans:
            st.session_state[key] = default

main, side = ai_columns()
if side is not None:
    # 선택 상자 값은 그리기 전에도 세션에 있다. 저장안이 없거나 같은 안이면 Baseline만
    pair = (st.session_state.get("hist_ref"), st.session_state.get("hist_target"))
    focus = pair if saved and pair[0] != pair[1] else (BASELINE_ID,)
    ai_panel(side, AIContext("history", sido.key, sido.name, plans, focus, None, base.rules))

with main:
    st.info(SESSION_NOTE)
    section_header("저장 목록")
    st.table(plan_list(baseline, saved).set_index("시나리오"))
    if not saved:
        st.caption(EMPTY_NOTE)
        st.stop()

    section_header("두 안 비교", "차이 = 비교 대상 − 기준")
    with st.container(horizontal=True, gap="small"):
        ref_id = st.selectbox("기준", list(plans), key="hist_ref", format_func=lambda pid: plan_label(plans[pid]),
                              width=260)
        target_id = st.selectbox("비교 대상", list(plans), key="hist_target",
                                 format_func=lambda pid: plan_label(plans[pid]), width=260)
    if ref_id == target_id:
        st.warning("서로 다른 두 안을 고르세요.")
        st.stop()

    ref, target = plans[ref_id], plans[target_id]
    c = compare_snapshots(ref, target)
    st.table(comparison_table(baseline, ref, target))
    lines = [conditions_text(ref, target, c), demand_text(c), f"**{outcome_text(c, reference_name(ref))}**"]
    st.markdown("  \n".join(line for line in lines if line))
    st.caption(EXPORT_NOTE)

    draft_key = f"sim_draft_{sido.key}"
    editing = st.session_state.get(draft_key) or Draft()

    def reedit(snapshot: PlanSnapshot) -> None:
        """그 시도의 Draft를 저장안의 조작으로 바꾸고 시뮬레이션 화면으로 간다. 저장안은 바뀌지 않는다."""
        st.session_state[draft_key] = draft_from_snapshot(snapshot, base, editing)
        st.session_state.sido = sido.key
        st.session_state.reedit_pending = None
        st.switch_page(SIM_PAGE)

    with st.container(horizontal=True, gap="small"):
        reedit_clicked = st.button(f"{target_id} 복사하여 다시 편집", key="reedit", disabled=target_id == BASELINE_ID)
        st.download_button("비교 CSV 내려받기", comparison_csv(baseline, ref, target), key="dl_csv",
                           file_name=f"compare_{ref_id}_{target_id}.csv", mime="text/csv")
        st.download_button("JSON 내려받기", comparison_json(baseline, ref, target), key="dl_json",
                           file_name=f"compare_{ref_id}_{target_id}.json", mime="application/json")
    if reedit_clicked:
        if has_unsaved_edits(editing, all_saved, sido.key):
            st.session_state.reedit_pending = target_id
        else:
            reedit(target)
    pending = st.session_state.get("reedit_pending")
    if pending in plans:  # 다른 화면에서 시도를 바꾸고 돌아오면 다른 시도의 ID가 남아 있을 수 있다
        st.warning(f"{sido.name}의 편집 중인 안을 버리고 {pending} 저장안을 불러올까요? "
                   f"저장하지 않은 변경 {len(editing.operations)}건이 있습니다. 불러오면 Undo로 되돌릴 수 없습니다.")
        with st.container(horizontal=True, gap="small"):
            confirm = st.button("버리고 불러오기", key="reedit_confirm", type="primary")
            cancel = st.button("취소", key="reedit_cancel")
        if confirm:
            reedit(plans[pending])
        if cancel:
            st.session_state.reedit_pending = None
            st.rerun()
