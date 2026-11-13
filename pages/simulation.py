"""시뮬레이션(Simulation Studio): Baseline에서 업체 이동·노선 운행 제외·물량 변경을 쌓고 검증해 비교한다.

Draft는 세션(sim_draft)에 두고, 계산은 core.simulation만 부른다. 적재 미리보기는 솔버 없이 배정만 적용한 값이다.
선택지는 현재안에서 가능한 조작만 담으므로 Draft.add의 ValueError는 화면에서 나지 않는다(나면 버그).
"""
import html

import pandas as pd
import streamlit as st

from core.analytics import load_band, utilization_pct
from core.reassignment import ChangeDemand, DeactivateRoute, MoveSupplier, assign
from core.simulation import PRESETS, Draft, apply_preset, compare, moved_suppliers
from core.virtual_clock import to_duration
from ui.baseline_data import load_simulation_base
from ui.components import (DRAFT_BADGE, FLASK, FONT, INK, MUTED_INK, SUB_INK, load_bar, notice, page_title,
                           section_header, sidebar)

PRESET_LABELS = {"S1": "S1 R05 제거", "S2": "S2 S15 이동", "S3": "S3 S15 물량 +30%"}
STATUS_TEXT = {"DRAFT": "현재안 미검증", "VALIDATED": "실행 가능 · 최적성 미보장", "INVALID": "검증 실패",
               "NO_SOLUTION_FOUND": "실행 가능 여부 미확정", "INFEASIBLE": "현재 배정·제약에서 불가능",
               "ERROR": "계산 오류"}
COST_UP = "실행 가능하지만 비용 증가"
# 상태 → (배경, 글자색)
STATUS_COLORS = {"DRAFT": ("#efefec", "#45464a"), "VALIDATED": ("#e3f1e3", "#1e6b34"),
                 "INVALID": ("#fbeaea", "#9b2626"), "NO_SOLUTION_FOUND": ("#fdf2d6", "#6e4a00"),
                 "INFEASIBLE": ("#fbeaea", "#9b2626"), "ERROR": ("#fbeaea", "#9b2626")}
ROUTE_RESULT_TEXT = {"FOUND": "방문 순서 찾음", "NO_SOLUTION_FOUND": STATUS_TEXT["NO_SOLUTION_FOUND"],
                     "INFEASIBLE": STATUS_TEXT["INFEASIBLE"], "ERROR": STATUS_TEXT["ERROR"]}
CHECKS = [("V01", "업체 방문 완전성"), ("V02", "적재량"), ("V03", "상차 가능 시간"), ("V06", "FC 복귀 마감"),
          ("V07", "차량·노선 한도"), ("V08", "운행 가능 시간"), ("V09", "운행 제외 노선에 업체 없음"),
          ("V11", "운행 노선 업체 최소 3곳")]
OP_KINDS = ("업체 재배정", "노선 운행 제외", "물량 변경")
RED = "#9b2626"

base = load_simulation_base()
rules, capacity = base.rules, base.capacity
sidebar(base.baseline.versions)
if "sim_draft" not in st.session_state:
    st.session_state.sim_draft = Draft()
draft: Draft = st.session_state.sim_draft
preview = assign(base.routes, draft.operations, base.suppliers)
result = draft.result
current = result is not None and result.input_revision == draft.revision
comparison = compare(base, result) if current and result.kpis is not None else None


def html_block(body: str) -> None:
    st.html(f'<div style="font-family:{FONT};color:{INK};font-size:13px;line-height:1.6">{body}</div>')


def status_label(status: str) -> str:
    if status == "VALIDATED" and comparison is not None and comparison.cost_diff > 0:
        return COST_UP
    return STATUS_TEXT[status]


def pill(text: str, bg: str, fg: str) -> str:
    return (f'<span style="display:inline-flex;padding:3px 12px;border-radius:999px;background:{bg};color:{fg};'
            f'font-size:13px;font-weight:600;white-space:nowrap">{text}</span>')


def describe(op) -> str:
    if isinstance(op, MoveSupplier):
        return f"{op.supplier_id} {op.from_route} → {op.to_route}"
    if isinstance(op, DeactivateRoute):
        return f"{op.route_id} 운행 제외"
    return f"{op.supplier_id} 물량 {base.suppliers[op.supplier_id].base_demand} → {op.new_demand}"


# ---- 조작(버튼 콜백). 콜백은 화면을 그리기 전에 돌므로 아래 화면은 바뀐 Draft를 그린다 ----
def set_draft(new: Draft) -> None:
    st.session_state.sim_draft = new


def on_preset(name: str) -> None:
    set_draft(apply_preset(name, base, st.session_state.sim_draft))


def on_add() -> None:
    s = st.session_state
    kind = s.op_kind
    if kind == "업체 재배정":
        op = MoveSupplier(s.move_supplier, s.sim_from_route, s.move_target)
    elif kind == "노선 운행 제외":
        op = DeactivateRoute(s.deactivate_route)
    else:
        op = ChangeDemand(s.demand_supplier, int(s.demand_value))
    set_draft(s.sim_draft.add(op, base))


def on_demand_supplier() -> None:
    st.session_state.demand_value = preview.suppliers[st.session_state.demand_supplier].base_demand


# ---- 맨 위 줄 ----
status = draft.status
bg, fg = STATUS_COLORS[status]
with st.container(horizontal=True, vertical_alignment="center", gap="small"):
    page_title("시뮬레이션", DRAFT_BADGE, FLASK)
    st.html(pill(status_label(status), bg, fg), width="content")
    st.caption("저장 가능 · 기록은 Phase 3" if draft.can_save else "저장 잠김", width="content")
notice()
with st.container(horizontal=True, vertical_alignment="center", gap="small"):
    st.caption("예시 사례", width="content")
    for name in PRESETS:
        st.button(PRESET_LABELS[name], key=f"preset_{name}", on_click=on_preset, args=(name,))
    st.space("stretch")
    st.button("Undo", key="undo", disabled=not draft.operations, on_click=lambda: set_draft(draft.undo()))
    st.button("초기화", key="reset", disabled=not draft.operations, on_click=lambda: set_draft(draft.reset()))
    st.button("저장 · Phase 3", key="save", disabled=True)

# ---- 위: 변경 작업 | 노선 편집 ----
edit_col, route_col = st.columns([1, 2], gap="medium")
plans = {r.route_id: r for r in preview.routes}
active_ids = [r.route_id for r in preview.routes if r.active]

with edit_col:
    section_header("변경 작업")
    kind = st.radio("작업 종류", OP_KINDS, key="op_kind", label_visibility="collapsed")
    if kind == "업체 재배정":
        sources = [r.route_id for r in preview.routes if r.supplier_ids]
        if "sim_from_route" not in st.session_state:  # 처음 들어올 때만 주소창 값을 읽는다
            st.session_state.sim_from_route = st.query_params.get("route")
        if st.session_state.sim_from_route not in sources:
            st.session_state.sim_from_route = sources[0]
        source = st.selectbox("출발 노선", sources, key="sim_from_route")
        supplier = st.selectbox("업체", plans[source].supplier_ids, key="move_supplier")
        targets = [rid for rid in active_ids if rid != source]
        target = st.selectbox("대상 노선", targets, key="move_target")
        ready = supplier is not None and target is not None
    elif kind == "노선 운행 제외":
        route_id = st.selectbox("운행 제외할 노선", active_ids, key="deactivate_route")
        if route_id is not None and plans[route_id].supplier_ids:
            st.caption(f"남은 업체 {len(plans[route_id].supplier_ids)}곳은 다른 노선으로 옮겨야 검증을 통과합니다.")
        ready = route_id is not None
    else:
        sid = st.selectbox("업체", sorted(base.suppliers), key="demand_supplier", on_change=on_demand_supplier)
        if "demand_value" not in st.session_state:
            st.session_state.demand_value = preview.suppliers[sid].base_demand
        value = st.number_input("새 물량", min_value=0, max_value=capacity, step=1, key="demand_value")
        original = base.suppliers[sid].base_demand
        change = f" ({(value - original) * 100 / original:+.1f}%)" if original else ""
        st.caption(f"원래 물량 {original} → {value}{change}")
        ready = True
    st.button("변경 추가", key="add_op", type="primary", disabled=not ready, on_click=on_add)

    section_header("변경 이력")
    html_block("".join(f"<div>{i}. {describe(op)}</div>" for i, op in enumerate(draft.operations, start=1))
               or f'<span style="color:{MUTED_INK}">아직 변경이 없습니다.</span>')

with route_col:
    shown = result.replay.routes if current else preview.routes  # 실행 뒤에는 계산한 방문 순서
    section_header("노선 편집 · 현재안", "" if current else "적재는 바로 계산 · 시간·경로 미검증",
                   "실행한 방문 순서" if current else "새 업체는 기존 순서 뒤에 붙여 보입니다")
    original_route = {sid: r.route_id for r in base.routes for sid in r.supplier_ids}
    rows = []
    for r in shown:
        ids = " ".join(sid if original_route[sid] == r.route_id
                       else f'<span style="background:#fff4d6;border-radius:3px;padding:0 3px">{sid}</span>'
                       for sid in r.supplier_ids)
        if not r.active:
            rows.append(f'<div style="display:flex;gap:12px;color:{MUTED_INK}"><b style="width:36px">{r.route_id}</b>'
                        f'<span style="text-decoration:line-through">운행 제외</span>'
                        f'<span>남은 업체 {len(r.supplier_ids)}곳 {ids}</span></div>')
            continue
        load = sum(preview.suppliers[sid].base_demand for sid in r.supplier_ids)
        util = utilization_pct(load, capacity)
        warn = (f'<div style="color:{RED};font-size:12px;margin-left:48px">업체 {len(r.supplier_ids)}곳 · '
                f'운행 제외하거나 업체를 {rules.min_suppliers_per_route}곳 이상으로</div>'
                if len(r.supplier_ids) < rules.min_suppliers_per_route else "")
        rows.append(f'<div style="display:flex;align-items:center;gap:12px"><b style="width:36px">{r.route_id}</b>'
                    f'<span style="flex:2 1 0">{ids or "업체 없음"}</span>'
                    f'<span style="flex:1 1 0;display:flex">{load_bar(load_band(util, rules), util)}</span>'
                    f'<span style="width:110px;text-align:right">{util:.1f}% · {load}</span></div>{warn}')
    leftover = sum(len(r.supplier_ids) for r in preview.routes if not r.active)
    html_block('<div style="display:flex;flex-direction:column;gap:8px">' + "".join(rows) + "</div>"
               f'<div style="margin-top:8px;color:{SUB_INK}">미배정 업체 {leftover}곳'
               + (" (운행 제외 노선에 남음)" if leftover else "") + "</div>")
    st.button("시뮬레이션 실행", key="run", type="primary", disabled=current or not draft.operations,
              on_click=lambda: set_draft(draft.run(base)))

# ---- 아래: 결과 ----
st.divider()
if result is None:
    st.info("시뮬레이션 실행을 누르면 결과가 나옵니다.")
    st.stop()
if not current:
    st.warning(f"이전 입력(rev {result.input_revision})의 결과 · 현재안 미검증. 시뮬레이션 실행을 다시 누르세요.")
label = status_label(result.status) if current else STATUS_TEXT[result.status]
replay = result.replay
kpi_tab, change_tab, check_tab = st.tabs(["KPI 비교", "노선 변경", "제약 검사"])

with kpi_tab:
    if result.kpis is None:
        html_block("해를 찾지 못한 노선이 있어 거리·비용을 계산하지 않았습니다.<br>"
                   + "<br>".join(f"{rid} · {ROUTE_RESULT_TEXT[r.status]}" + (f" · {html.escape(r.detail)}" if r.detail else "")
                                 for rid, r in replay.route_results.items() if r.status != "FOUND"))
    else:
        c = comparison if current else compare(base, result)
        before_slack = base.baseline.routes.fc_slack.min()
        after_slack = result.kpis[0].fc_slack.min()
        table = pd.DataFrame(
            [[c.before["vehicles_used"], f"{c.before['total_distance']:.2f}", f"{c.before['total_cost']:.2f}",
              f"{c.before['overall_utilization_pct']:.1f}%", to_duration(before_slack, rules)],
             [c.after["vehicles_used"], f"{c.after['total_distance']:.2f}", f"{c.after['total_cost']:.2f}",
              f"{c.after['overall_utilization_pct']:.1f}%", to_duration(after_slack, rules)],
             [f"{c.after['vehicles_used'] - c.before['vehicles_used']:+d}",
              f"{c.after['total_distance'] - c.before['total_distance']:+.2f}",
              f"{c.cost_diff:+.2f} ({c.cost_pct:+.1f}%)",
              f"{c.after['overall_utilization_pct'] - c.before['overall_utilization_pct']:+.1f}%p",
              to_duration(after_slack - before_slack, rules)]],
            index=["Baseline", f"현재안 rev {result.input_revision}", "차이"],
            columns=["운행 차량", "총 거리 (예상)", "예상 총비용", "전체 적재율", "최소 FC 마감 여유"])
        st.table(table)
        _, constraints, cost_model = base.baseline.versions
        demand = "동일" if c.same_demand else "다름"
        lines = [f"비교 조건: 업체별 수요 {demand} · 운영 제약 {constraints} 동일 · 비용 기준 {cost_model} 동일"
                 f" · 검증 Baseline 통과 / 현재안 {label}"]
        if c.demand_changes:
            lines.append("수요 조건이 다름: " + ", ".join(f"{sid} {old} → {new}" for sid, old, new in c.demand_changes))
        if current and result.status == "VALIDATED":
            pct = abs(c.cost_pct)
            if c.cost_diff < 0 and c.same_demand:
                lines.append(f"<b>노선 통합/업체 재배정으로 시뮬레이션상 예상 운송비 지수 {pct:.1f}% 절감</b>")
            elif c.cost_diff < 0:
                lines.append(f"<b>변경된 물량 조건에 맞춰 배차를 조정한 결과, 기존 운영 대비 예상비용 {pct:.1f}% 절감</b>")
            elif c.cost_diff > 0:
                lines.append(f"<b>예상비용 증가 {pct:.1f}%</b>")
            else:
                lines.append("<b>예상비용 변화 없음</b>")
        elif result.status != "VALIDATED":
            lines.append("검증을 통과하지 못한 안이라 위 값은 미리보기입니다.")
        html_block("<br>".join(lines))

with change_tab:
    moves = moved_suppliers(base.routes, replay.routes)
    demand_changes = [(sid, base.suppliers[sid].base_demand, s.base_demand) for sid, s in sorted(replay.suppliers.items())
                      if s.base_demand != base.suppliers[sid].base_demand]
    before = {r.route_id: r for r in base.routes}
    order_lines = [f"{r.route_id}: {' → '.join(before[r.route_id].supplier_ids)}  ⇒  "
                   + ("운행 제외" if not r.active else " → ".join(r.supplier_ids) or "업체 없음")
                   for r in replay.routes if r != before[r.route_id]]
    html_block(
        "<b>노선을 옮긴 업체</b><br>" + ("<br>".join(f"{sid} {a} → {b}" for sid, a, b in moves) or "없음")
        + "<br><br><b>물량을 바꾼 업체</b><br>"
        + ("<br>".join(f"{sid} {a} → {b}" for sid, a, b in demand_changes) or "없음")
        + "<br><br><b>방문 순서 (Baseline ⇒ 현재안)</b><br>" + ("<br>".join(order_lines) or "변화 없음"))

with check_tab:
    lines = ["<b>손댄 노선의 방문 순서 계산</b>"]
    lines += [f"{rid} · {ROUTE_RESULT_TEXT[r.status]}" + (f" · {html.escape(r.detail)}" if r.detail else "")
              for rid, r in replay.route_results.items()] or ["손댄 운행 노선 없음"]
    lines.append("<br><b>필수 제약</b>")
    if replay.check is None:
        lines.append("해를 찾지 못한 노선이 있어 전체 계획을 검증하지 않았습니다.")
    else:
        for code, name in CHECKS:
            found = [v for v in replay.check.violations if v.code == code]
            mark = (f'<span style="color:{RED};font-weight:600">위반</span>' if found
                    else '<span style="color:#006300;font-weight:600">통과</span>')
            detail = "; ".join(" ".join(x for x in (v.route_id, v.supplier_id, v.detail) if x) for v in found)
            lines.append(f"{code} {name} · {mark}" + (f" · {html.escape(detail)}" if detail else ""))
        lines.append(f'<span style="color:{MUTED_INK}">V04 상차 소요·V05 이동·대기는 시각 계산식으로 보장됩니다.</span>')
    if result.kpis is not None:
        lines.append("<br><b>노선별 FC 마감 여유 · 가장 작은 상차 시작 여유</b>")
        stops = result.kpis[1]
        for r in result.kpis[0].itertuples():
            slack = stops[stops.route_id == r.route_id].pickup_start_slack
            pickup = to_duration(slack.min(), rules) if len(slack) else "-"
            negative = r.fc_slack < 0 or (len(slack) and slack.min() < 0)
            color = RED if negative else INK
            lines.append(f'<span style="color:{color}">{r.route_id} · FC 마감 여유 {to_duration(r.fc_slack, rules)}'
                         f" · 상차 시작 여유 {pickup}</span>")
    html_block("<br>".join(lines))
