"""노선 상세(Route Management): 고른 시도의 고정 Baseline 한 노선을 지표·경로도·제약 검토·타임라인·업체 목록으로 본다.

값은 load_baseline() 결과를 그대로 쓰고, 시각 글자는 core/virtual_clock.py로 만든다.
"""
import pandas as pd
import streamlit as st

from ai.tools import AIContext
from core.scenarios import BASELINE_ID, baseline_snapshot
from core.virtual_clock import to_clock, to_clock_range, to_duration
from ui.ai_panel import ai_columns, ai_panel, ai_toggle
from ui.baseline_data import load_baseline, load_sidos, load_simulation_base, sido_of_route
from ui.charts import route_map, route_timeline
from ui.components import (CHECK, CROSS, FONT, INK, MUTED_INK, SIM_PAGE, SUB_INK, kpi_cards, notice, page_title,
                           route_statuses, section_header, sidebar, sido_select, status_badges, svg_icon, unit)

# 노선 선택. 이 화면에 처음 들어올 때만 주소창 값을 읽는다(위젯 index를 주소창 값으로 다시 계산하면
# 시도를 두 번 바꿀 때 선택이 어긋난다). 주소창 노선이 있으면 그 노선의 시도가 우선이고, 잘못된 값이면 첫 시도의
# 첫 노선, 없으면 지금 고른 시도의 첫 노선이다. 세션·주소창 키는 앞으로 생길 시나리오 상태와 다른 이름을 쓴다.
# 제목·Baseline 배지 바로 옆에 드롭다운을 붙이려고 열 비율 대신 왼쪽부터 쌓는 가로 묶음을 쓴다.
if "baseline_route" not in st.session_state and "route" in st.query_params:
    rid = st.query_params["route"]
    sido_key = sido_of_route(rid)
    if sido_key is None:
        sido_key = load_sidos()[0].key
        rid = load_baseline(sido_key).routes.route_id.iloc[0]
    st.session_state.sido, st.session_state.baseline_route = sido_key, rid
with st.container(horizontal=True, vertical_alignment="bottom", gap="medium"):
    page_title("노선 상세")
    sido = sido_select()
    report = load_baseline(sido.key)
    routes = report.routes.set_index("route_id")
    options = list(routes.index)

    def label(rid: str) -> str:
        statuses = route_statuses(routes.loc[rid])
        return f"{routes.loc[rid, 'sigungu']} · {rid}" + (f" ({', '.join(statuses)})" if statuses else "")

    if st.session_state.get("baseline_route") not in options:
        st.session_state.baseline_route = options[0]
    rid = st.selectbox(f"노선 ({sido.name})", options, key="baseline_route", format_func=label, width=240)
    st.caption(f"FC {sido.fc_sigungu} (가상)", width="content")
    st.caption("가상 배치 주소 · 실제 위치 아님", width="content")
    ai_toggle()
st.query_params["route"] = rid
sidebar(report.versions)
rules = report.rules
main, side = ai_columns()
if side is not None:
    baseline = baseline_snapshot(load_simulation_base(sido.key), sido.key)
    ai_panel(side, AIContext("route", sido.key, sido.name, {BASELINE_ID: baseline}, (BASELINE_ID,), rid, rules))
with main:
    notice()

    route = routes.loc[rid]
    own = report.stops[report.stops.route_id == rid].reset_index(drop=True)
    deadline = to_clock(rules.fc_deadline, rules)
    return_clock = to_clock(route.return_time, rules)

    head_col, button_col = st.columns([5, 1.6], vertical_alignment="center")
    with head_col:
        st.html(f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px;font-family:{FONT};color:{INK}">'
                f'<h2 style="margin:0;padding:0;font-size:22px;font-weight:700">{rid}</h2>'
                f'<span style="font-size:14px;color:{MUTED_INK}">{route.sido} {route.sigungu} · 차량 {route.vehicle_id}'
                f' · 업체 {route.supplier_count}곳</span>{status_badges(route_statuses(route))}</div>')
    with button_col:
        st.page_link(SIM_PAGE, label="이 노선 시뮬레이션", query_params={"route": rid})

    kpi_cards([
        ("적재율", f"{route.utilization_pct:.1f}%", f"집하 {route.total_load} / 용량 {route.capacity}"),
        ("방문 업체", f"{route.supplier_count}{unit('곳')}", " → ".join(own.supplier_id)),
        ("노선 거리 (예상)", f"{route.distance:.2f}{unit('거리 단위')}", "FC 출발~복귀 직선 거리 합"),
        ("노선 비용 (예상)", f"{route.route_cost:.2f}{unit('비용 지수')}",
         f"고정비 {route.fixed_cost} + 거리비 {route.distance_cost:.2f}"),
        ("FC 마감 여유", to_duration(route.fc_slack, rules), f"마감 {deadline} − 복귀 {return_clock} (예상)"),
    ])

    def check_row(name: str, ok: bool, detail: str) -> str:
        color, icon, verdict = ("#006300", CHECK, "통과") if ok else ("#9b2626", CROSS, "위반")
        return (f'<div style="display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-bottom:1px solid #f0efec">'
                f'<span style="flex:none;margin-top:2px">{svg_icon(icon, color, 18)}</span><div>'
                f'<div style="font-size:14px;font-weight:600">{name} <span style="color:{color}">{verdict}</span></div>'
                f'<div style="font-size:13px;color:{SUB_INK};margin-top:2px">{detail}</div></div></div>')


    def relation(ok: bool) -> str:
        return "≤" if ok else ">"


    map_col, check_col = st.columns([3, 2])
    with map_col.container(border=True):
        head, toggle_col = st.columns([3, 2], vertical_alignment="center")
        with head:
            section_header("경로도", "좌표 평면 · 실제 지도 아님")
        with toggle_col:
            show_others = st.toggle("주변 다른 노선 업체 보기", value=True)
        st.plotly_chart(route_map(report.stops, rid, rules, show_others), config={"displaylogo": False})
        st.caption("번호 = 방문 순서 · 선택한 노선이 들어오게 자동 확대됩니다. 점에 마우스를 올리면 업체 ID·수요·상차 가능 시간이"
                   " 보이고, 확대·이동할 수 있습니다.")
    with check_col.container(border=True):
        section_header("제약 검토")
        checks = [
            check_row("적재량", route.load_ok,
                      f"최대 누적 {route.max_load} {relation(route.load_ok)} 용량 {route.capacity}"),
            check_row("상차 가능 시간", route.pickup_ok,
                      f"{route.supplier_count}곳 모두 상차 가능 시간 안에 상차 시작" if route.pickup_ok
                      else "상차 가능 시간 끝을 넘겨 상차를 시작한 업체가 있습니다"),
            check_row("FC 복귀 마감", route.deadline_ok,
                      f"복귀 {return_clock} {relation(route.deadline_ok)} 마감 {deadline}"),
            check_row("운행 시간", route.duration_ok,
                      f"운행 {to_duration(route.duration, rules)} {relation(route.duration_ok)}"
                      f" 상한 {to_duration(rules.max_duration, rules)}"),
        ]
        passed = (f'<p style="margin:12px 0 0;font-size:12px;line-height:1.6;color:{MUTED_INK}">기준 계획 전체'
                  f'({report.plan["active_routes"]}노선·{report.plan["supplier_count"]}곳)는 필수 제약 V01~V09와 V11을'
                  f' 모두 통과했습니다.</p>') if report.validation_passed else ""
        st.html(f'<div style="font-family:{FONT};color:{INK}">{"".join(checks)}{passed}</div>')

    durations = " · ".join(to_duration(d, rules) for d in dict.fromkeys(own.service_duration))
    with st.container(border=True):
        section_header("방문 순서 타임라인",
                       f"가상 시각 · 하루 {to_clock(0, rules)}~{deadline} · {to_clock(rules.departure_time, rules)} 출발 가정")
        st.plotly_chart(route_timeline(report.stops, route, rules), config={"displaylogo": False})
        sentences = ["상차 가능 시간은 그 업체에서 상차를 <b>시작</b>할 수 있는 시간 범위입니다. 일찍 도착하면 시작 시각까지"
                     " 기다리고, 끝 시각이 지나면 상차를 시작할 수 없습니다."]
        waits = own[own.wait > 0]
        if len(waits):
            w = waits.loc[waits.wait.idxmax()]
            sentences.append(f"차량은 {to_clock(w.arrival, rules)}에 {w.supplier_id}에 도착하지만 상차 가능 시간이"
                             f" {to_clock(w.pickup_ready, rules)}부터라 {to_duration(w.wait, rules)}을 기다립니다.")
        sentences.append(f"업체 한 곳 상차에는 {durations}이 걸립니다.")
        st.html(f'<p style="margin:0;font-family:{FONT};font-size:12px;line-height:1.6;color:{MUTED_INK}">'
                f'{" ".join(sentences)}</p>')

    with st.container(border=True):
        section_header("업체 목록", "시각은 가상 시각", "(예상) = 모델 계산값 · 상차 시작 여유 = 상차 가능 시간 끝 − 상차 시작")
        st.dataframe(pd.DataFrame({
            "순서": own.seq,
            "업체": own.supplier_id,
            "수요": own.demand,
            "상차 가능 시간": [to_clock_range(a, b, rules) for a, b in zip(own.pickup_ready, own.pickup_due)],
            "도착 (예상)": [to_clock(t, rules) for t in own.arrival],
            "상차 시작 (예상)": [to_clock(t, rules) for t in own.service_start],
            "대기": [to_duration(t, rules) for t in own.wait],
            "상차 시작 여유": [to_duration(t, rules) for t in own.pickup_start_slack],
            "누적 적재": own.load_after_pickup,
        }), hide_index=True)
        st.html(f'<p style="margin:0;font-family:{FONT};font-size:12px;color:{SUB_INK}">FC 복귀 (예상) {return_clock}'
                f' · FC 마감 {deadline} · 마감 여유 {to_duration(route.fc_slack, rules)}'
                f' · 대기 합계 {to_duration(route.wait_total, rules)} · 상차 1곳당 {durations}</p>')
