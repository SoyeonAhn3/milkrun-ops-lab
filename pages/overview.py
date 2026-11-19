"""운영 현황(Overview): 고른 시도의 고정 Baseline 6노선의 전체 지표, 먼저 볼 노선, 노선별 현황.

값은 load_baseline() 결과를 그대로 쓰고, 시각 글자는 core/virtual_clock.py로 만든다.
"""
import streamlit as st

from ai.tools import AIContext
from core.scenarios import BASELINE_ID, baseline_snapshot
from core.virtual_clock import to_clock, to_duration, to_exact_duration
from ui.ai_panel import ai_columns, ai_panel, ai_toggle
from ui.baseline_data import load_baseline, load_simulation_base
from ui.components import (CAPACITY_RISK, DEADLINE_ALERT, FONT, INK, MUTED_INK, SIM_PAGE, SUB_INK, UNDERLOADED, kpi_cards,
                           load_bar, notice, page_title, route_statuses, section_header, sidebar, sido_select,
                           status_badges)

ROUTE_PAGE = "pages/route_management.py"
TABLE_GRID = ("display:grid;grid-template-columns:minmax(150px,1.5fr) minmax(96px,1fr) minmax(190px,2.3fr) "
              "repeat(5,minmax(64px,1fr));gap:10px;align-items:center;font-variant-numeric:tabular-nums")

with st.container(horizontal=True, vertical_alignment="bottom", gap="medium"):
    page_title("운영 현황")
    sido = sido_select()
    st.caption(f"FC {sido.fc_sigungu} (가상)", width="content")
    ai_toggle()
report = load_baseline(sido.key)
sidebar(report.versions)
rules, plan, routes = report.rules, report.plan, report.routes
main, side = ai_columns()
if side is not None:
    baseline = baseline_snapshot(load_simulation_base(sido.key), sido.key)
    ai_panel(side, AIContext("overview", sido.key, sido.name, {BASELINE_ID: baseline}, (BASELINE_ID,), None, rules))


with main:
    def html(body: str) -> None:
        st.html(f'<div style="font-family:{FONT};color:{INK}">{body}</div>')


    notice()

    kpi_cards([
        ("운행 노선 · 차량", f"{plan['active_routes']}",
         "차량 1대당 노선 1개" if plan["active_routes"] == plan["vehicles_used"] else f"차량 {plan['vehicles_used']}대"),
        ("공급업체", f"{plan['supplier_count']}", f"누락 {plan['missing_suppliers']} · 중복 {plan['duplicate_suppliers']}"),
        ("전체 적재율", f"{plan['overall_utilization_pct']:.1f}%", f"집하 {plan['total_load']} / 용량 {plan['total_capacity']}"),
        ("총 운송 거리 (예상)", f"{plan['total_distance']:.2f}", "거리 단위"),
        ("예상 총비용", f"{plan['total_cost']:.2f}",
         f"비용 지수 · 고정비 {plan['fixed_cost_total']} + 거리비 {plan['distance_cost_total']:.2f}"),
    ])

    # 먼저 볼 노선: Capa 위험 → 저적재 → 마감 임박, 같은 종류는 노선 ID 순(routes는 노선 ID 순)
    LOAD_NOTES = {CAPACITY_RISK: "추가 물량 여유가 없습니다. 용량 초과(제약 위반)는 아닙니다.",
                  UNDERLOADED: "다른 노선과 통합을 검토할 만합니다."}
    risk_cards = [(status, r) for status in (CAPACITY_RISK, UNDERLOADED, DEADLINE_ALERT)
                  for r in routes.itertuples() if status in route_statuses(routes.loc[r.Index])]
    alert_rule = f"여유 {to_exact_duration(rules.deadline_slack_alert, rules)} 이하"
    has_deadline_card = any(status == DEADLINE_ALERT for status, _ in risk_cards)
    columns = st.columns([3] * len(risk_cards) + ([] if has_deadline_card else [2.2]))
    for col, (status, r) in zip(columns, risk_cards):
        note = (f"적재 {r.total_load} / 용량 {r.capacity}. {LOAD_NOTES[status]}" if status in LOAD_NOTES
                else f"FC 복귀 {to_clock(r.return_time, rules)} (예상) · 마감 여유 {to_duration(r.fc_slack, rules)}"
                     f" ({alert_rule}).")
        with col.container(border=True):
            html(f'<div style="display:flex;flex-direction:column;gap:10px">'
                 f'<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">{status_badges([status])}'
                 f'<span style="font-size:13px;color:{MUTED_INK}">{r.sido} {r.sigungu}</span></div>'
                 f'<div style="display:flex;align-items:baseline;gap:10px;font-size:26px">'
                 f'<b>{r.route_id}</b><span style="font-weight:600">{r.utilization_pct:.1f}%</span></div>'
                 f'<div style="display:flex">{load_bar(r.load_band, r.utilization_pct)}</div>'
                 f'<p style="margin:0;font-size:13px;line-height:1.6;color:{SUB_INK}">{note}</p></div>')
            st.page_link(ROUTE_PAGE, label="노선 상세 보기 →", query_params={"route": r.route_id})
    if not has_deadline_card:
        closest = routes.loc[routes.fc_slack.idxmin()]
        with columns[-1].container(border=True):
            html(f'<div style="display:flex;flex-direction:column;gap:10px">'
                 f'<div style="font-size:13px;font-weight:600;color:{SUB_INK}">FC 마감 임박 '
                 f'<span style="font-weight:400;color:{MUTED_INK}">({alert_rule})</span></div>'
                 f'<div style="font-size:26px;font-weight:600">없음</div>'
                 f'<p style="margin:0;font-size:13px;line-height:1.6;color:{SUB_INK}">가장 작은 여유는 {closest.route_id}의 '
                 f'{to_duration(closest.fc_slack, rules)}입니다.</p></div>')

    with st.container(border=True):
        section_header("노선별 현황", aside=f"적재율 막대 기준: 저적재 {rules.underload_below_pct:g}% 미만 · Capa 위험 "
                                          f"{rules.capacity_risk_from_pct:g}% 이상 · (예상) = 모델 계산값 · 시각은 가상 시각")
        capacities = routes.capacity.unique()
        capacity_label = f"집하 / 용량 {capacities[0]}" if len(capacities) == 1 else "집하 / 용량"
        head = ["노선 · 가상 배치 주소", "상태", f"적재율 ({capacity_label})", "업체 수", "거리 (예상)", "비용 (예상)",
                "FC 복귀 (예상)", "마감 여유"]
        left, _ = st.columns([12, 1.4], vertical_alignment="center")
        with left:
            html(f'<div style="{TABLE_GRID};font-size:12px;color:{MUTED_INK};padding:4px 0;border-bottom:1px solid #e4e3de">'
                 + "".join(f'<div style="text-align:{"left" if i < 3 else "right"};white-space:nowrap">{h}</div>'
                           for i, h in enumerate(head))
                 + "</div>")
        for r in routes.itertuples():
            left, right = st.columns([12, 1.4], vertical_alignment="center")
            cells = [f"<b>{r.route_id}</b> <span style=\"color:{MUTED_INK}\">{r.sido} {r.sigungu}</span>",
                     status_badges(route_statuses(routes.loc[r.Index])),
                     f'<div style="display:flex;align-items:center;gap:10px">{load_bar(r.load_band, r.utilization_pct)}<span style="width:96px;'
                     f'white-space:nowrap">{r.utilization_pct:.1f}% <span style="color:{MUTED_INK}">· {r.total_load}</span>'
                     f'</span></div>',
                     f"{r.supplier_count}", f"{r.distance:.2f}", f"{r.route_cost:.2f}", to_clock(r.return_time, rules),
                     to_duration(r.fc_slack, rules)]
            with left:
                html(f'<div style="{TABLE_GRID};font-size:13px">'
                     + "".join(f'<div style="text-align:{"left" if i < 3 else "right"}">{c}</div>' for i, c in enumerate(cells))
                     + "</div>")
            with right:
                st.page_link(ROUTE_PAGE, label="상세 보기", query_params={"route": r.route_id})

        button_col, note_col = st.columns([1.4, 4], vertical_alignment="center")
        with button_col:
            st.page_link(SIM_PAGE, label="시뮬레이션 시작")
        at_threshold = routes[routes.utilization_pct == rules.underload_below_pct]
        if len(at_threshold):
            with note_col:
                html(" ".join(f'<span style="font-size:12px;color:{MUTED_INK}">{r.route_id}의 {r.utilization_pct:.1f}%는 저적재 기준'
                              f'({rules.underload_below_pct:g}% 미만)에 들지 않아 정상입니다.</span>'
                              for r in at_threshold.itertuples()))
