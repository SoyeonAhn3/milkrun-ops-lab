"""시나리오 기록(Scenario History): 고른 시도의 Baseline과 이 세션의 저장안을 목록으로 보고 두 안을 숫자 표로 비교한다.

저장안은 시뮬레이션 화면이 세션 saved_plans에 둔 것뿐이다(새로고침하면 사라진다). 계산은 core.scenarios만 부른다.
"""
import streamlit as st

from core.scenarios import (BASELINE_ID, EXPORT_NOTE, baseline_snapshot, compare_snapshots, comparison_table,
                            conditions_text, demand_text, outcome_text, plan_label, plan_list, reference_name)
from ui.baseline_data import load_simulation_base
from ui.components import CLOCK, page_title, section_header, sidebar, sido_select

SESSION_NOTE = "저장안은 이 브라우저 세션에만 남습니다. 새로고침하거나 창을 닫으면 사라지니, 남기려면 내려받으세요."
EMPTY_NOTE = "시뮬레이션에서 검증을 통과한 안을 저장하면 여기서 비교할 수 있습니다."

with st.container(horizontal=True, vertical_alignment="center", gap="small"):
    page_title("시나리오 기록", "저장안 · 이 세션", CLOCK)
    sido = sido_select(clear=("hist_ref", "hist_target"))
    st.caption(f"FC {sido.fc_sigungu} (가상)", width="content")
base = load_simulation_base(sido.key)
sidebar(base.baseline.versions)
baseline = baseline_snapshot(base, sido.key)
saved = [p for p in st.session_state.get("saved_plans", []) if p.sido_key == sido.key]

st.info(SESSION_NOTE)
section_header("저장 목록")
st.table(plan_list(baseline, saved).set_index("시나리오"))
if not saved:
    st.caption(EMPTY_NOTE)
    st.stop()

section_header("두 안 비교", "차이 = 비교 대상 − 기준")
plans = {BASELINE_ID: baseline, **{p.plan_id: p for p in saved}}
# 세션 값이 지금 선택지에 없으면(다른 시도의 저장안 등) 기본값: 기준 Baseline, 대상 가장 최근 저장안
for key, default in (("hist_ref", BASELINE_ID), ("hist_target", saved[-1].plan_id)):
    if st.session_state.get(key) not in plans:
        st.session_state[key] = default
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
