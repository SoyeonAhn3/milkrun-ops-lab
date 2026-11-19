"""시뮬레이션(Simulation Studio): Baseline에서 업체 이동·노선 운행 제외·물량 변경을 쌓고 검증해 비교한다.

위쪽은 변경 작업 | 전체 경로도 | 노선 현황, 아래는 손댄 노선 전후 → 전체 비교와 위험 변화 → 타임라인·노선 변경·제약 검사.
고른 시도의 노선·업체만 다룬다. Draft는 시도마다 세션(sim_draft_<시도 key>)에 따로 두고, 계산은 core.simulation만 부른다. 적재 미리보기는 솔버 없이 배정만 적용한 값이다.
선택지는 현재안에서 가능한 조작만 담으므로 Draft.add의 ValueError는 화면에서 나지 않는다(나면 버그).
"""
import html
from datetime import datetime

import pandas as pd
import streamlit as st

from ai.tools import AIContext
from core.analytics import load_band, utilization_pct
from core.reassignment import ChangeDemand, DeactivateRoute, MoveSupplier, assign
from core.scenarios import (BASELINE_ID, DRAFT_ID, STATUS_TEXT, baseline_snapshot, demand_text, draft_snapshot,
                            next_plan_id, outcome_text, save_snapshot, saved_id)
from core.simulation import (PRESETS, Draft, apply_preset, compare, demand_changes, moved_suppliers, nearest_supplier,
                             preset_operations, risk_changes, route_deltas)
from core.virtual_clock import to_clock, to_duration
from ui.ai_panel import ai_columns, ai_panel, ai_toggle
from ui.baseline_data import load_simulation_base, sido_of_route
from ui.charts import plan_map, route_timeline
from ui.components import (DEADLINE_ALERT, DRAFT_BADGE, FLASK, FONT, INK, LOAD_BAND_STATUS, MUTED_INK, SUB_INK,
                           load_bar, notice, page_title, section_header, sidebar, sido_select, status_badges)

COST_UP = "실행 가능하지만 비용 증가"
# 상태 → (배경, 글자색)
STATUS_COLORS = {"DRAFT": ("#efefec", "#45464a"), "VALIDATED": ("#e3f1e3", "#1e6b34"),
                 "INVALID": ("#fbeaea", "#9b2626"), "NO_SOLUTION_FOUND": ("#fdf2d6", "#6e4a00"),
                 "INFEASIBLE": ("#fbeaea", "#9b2626"), "ERROR": ("#fbeaea", "#9b2626")}
ROUTE_RESULT_TEXT = {"FOUND": "방문 순서 찾음", "NO_SOLUTION_FOUND": STATUS_TEXT["NO_SOLUTION_FOUND"],
                     "INFEASIBLE": STATUS_TEXT["INFEASIBLE"], "ERROR": STATUS_TEXT["ERROR"]}
RISK_TEXT = {**LOAD_BAND_STATUS, "DEADLINE_ALERT": DEADLINE_ALERT}
CHECKS = [("V01", "업체 방문 완전성"), ("V02", "적재량"), ("V03", "상차 가능 시간"), ("V06", "FC 복귀 마감"),
          ("V07", "차량·노선 한도"), ("V08", "운행 가능 시간"), ("V09", "운행 제외 노선에 업체 없음"),
          ("V11", "운행 노선 업체 최소 3곳")]
OP_KINDS = ("업체 재배정", "노선 운행 제외", "물량 변경")
RED, GREEN, NEW_BG = "#9b2626", "#006300", "#fff4d6"

# 주소창 노선(노선 상세의 `이 노선 시뮬레이션`)은 한 번만 쓰고 지운다. 남겨 두면 다시 그릴 때 시도를 되돌린다
if "route" in st.query_params:
    route_param = st.query_params["route"]
    del st.query_params["route"]
    if sido_of_route(route_param) is not None:
        st.session_state.sido = sido_of_route(route_param)
        st.session_state.sim_from_route = route_param

# 맨 위 줄: 제목·시도를 먼저 그리고, 상태 배지는 고른 시도의 Draft를 읽은 뒤 같은 줄에 붙인다
title_row = st.container(horizontal=True, vertical_alignment="center", gap="small")
with title_row:
    page_title("시뮬레이션", DRAFT_BADGE, FLASK)
    sido = sido_select(clear=("move_supplier", "move_target", "deactivate_route", "demand_supplier", "demand_value"))
    st.caption(f"FC {sido.fc_sigungu} (가상)", width="content")
base = load_simulation_base(sido.key)
DRAFT_KEY = f"sim_draft_{sido.key}"
rules, capacity = base.rules, base.capacity
sidebar(base.baseline.versions)
if DRAFT_KEY not in st.session_state:
    st.session_state[DRAFT_KEY] = Draft()
draft: Draft = st.session_state[DRAFT_KEY]
saved = st.session_state.setdefault("saved_plans", [])  # 모든 시도의 저장안(저장 순), 이 세션에만
saved_as = saved_id(saved, sido.key, draft.revision)
preview = assign(base.routes, draft.operations, base.suppliers)
plans = {r.route_id: r for r in preview.routes}
result = draft.result
current = result is not None and result.input_revision == draft.revision
comparison = compare(base, result) if current and result.kpis is not None else None
baseline_routes = base.baseline.routes.set_index("route_id")
region = {rid: f"{r.sido} {r.sigungu}" for rid, r in baseline_routes.iterrows()}  # 노선의 가상 배치 주소
before_plans = {r.route_id: r for r in base.routes}
original_route = {sid: r.route_id for r in base.routes for sid in r.supplier_ids}


def html_block(body: str) -> None:
    st.html(f'<div style="font-family:{FONT};color:{INK};font-size:13px;line-height:1.7">{body}</div>')


def status_label(status: str) -> str:
    if status == "VALIDATED" and comparison is not None and comparison.cost_diff > 0:
        return COST_UP
    return STATUS_TEXT[status]


def pill(text: str, bg: str, fg: str) -> str:
    return (f'<span style="display:inline-flex;padding:3px 12px;border-radius:999px;background:{bg};color:{fg};'
            f'font-size:13px;font-weight:600;white-space:nowrap">{text}</span>')


def load_of(rid: str) -> int:
    return sum(preview.suppliers[sid].base_demand for sid in plans[rid].supplier_ids)


def route_label(rid: str) -> str:
    """선택지: 노선 · 지역 · 현재 적재율과 상태."""
    if not plans[rid].active:
        return f"{rid} · {region[rid]} · 운행 제외"
    util = utilization_pct(load_of(rid), capacity)
    band = LOAD_BAND_STATUS.get(load_band(util, rules))
    return f"{rid} · {region[rid]} · {util:.1f}%" + (f" {band}" if band else "")


def target_label(rid: str) -> str:
    return f"{rid} · {region[rid]} · 여유 {capacity - load_of(rid)}"


def supplier_label(sid: str) -> str:
    return f"{sid} · 물량 {preview.suppliers[sid].base_demand}"


def demand_supplier_label(sid: str) -> str:
    """물량 변경 업체 선택지는 바뀌지 않는 원래 물량을 보인다. 글자가 바뀌면 브라우저가 보내는 예전 글자를 Streamlit이
    업체를 바꾼 것으로 보고 on_demand_supplier를 불러, 입력한 물량을 덮어쓰거나 시도 전환 때 지운 값을 읽는다."""
    return f"{sid} · 원래 물량 {base.suppliers[sid].base_demand}"


def chosen(key: str):
    """선택 상자의 ID. 브라우저는 값을 보이는 글자로 보내는데, 물량·적재율·여유가 바뀌면 예전 글자가 새 선택지에
    없어 Streamlit이 그 글자를 그대로 값으로 준다. 선택지 글자는 ID로 시작하므로 ID로 되돌린다."""
    value = st.session_state.get(key)
    return value.split(" · ")[0] if isinstance(value, str) else value


def restore_ids(*keys: str) -> None:
    for key in keys:
        if key in st.session_state:
            st.session_state[key] = chosen(key)


def signed_duration(dt: float) -> str:
    return ("+" if dt > 0 else "") + to_duration(dt, rules)


def describe(op) -> str:
    if isinstance(op, MoveSupplier):
        return f"{op.supplier_id} {op.from_route} → {op.to_route}"
    if isinstance(op, DeactivateRoute):
        return f"{op.route_id} 운행 제외"
    return f"{op.supplier_id} 물량 {base.suppliers[op.supplier_id].base_demand} → {op.new_demand}"


# ---- 조작(버튼 콜백). 콜백은 화면을 그리기 전에 돌므로 아래 화면은 바뀐 Draft를 그린다.
# 다시 그리기가 끊기면 이전 화면의 콜백이 불리므로, 콜백은 그려 둔 draft가 아니라 세션의 Draft를 읽는다.
# 콜백은 그려 둘 때의 시도(base, DRAFT_KEY)를 쓰므로 다른 시도의 Draft에 쓰지 않는다 ----
def set_draft(new: Draft) -> None:
    st.session_state[DRAFT_KEY] = new
    if "demand_supplier" in st.session_state:  # 물량 입력은 고른 업체의 현재 물량을 따른다
        st.session_state.demand_value = assign(base.routes, new.operations, base.suppliers).suppliers[
            chosen("demand_supplier")].base_demand


def session_draft() -> Draft:
    return st.session_state[DRAFT_KEY]


def preset_label(name: str) -> str:
    op = preset_operations(name, base)[-1]
    if name == "S1":
        return f"S1 {op.route_id} 제거"
    return f"S2 {op.supplier_id} 이동" if name == "S2" else f"S3 {op.supplier_id} 물량 +30%"


def on_preset(name: str) -> None:
    set_draft(apply_preset(name, base, session_draft()))


def on_add() -> None:
    s = st.session_state
    if s.op_kind == "업체 재배정":
        op = MoveSupplier(chosen("move_supplier"), chosen("sim_from_route"), chosen("move_target"))
    elif s.op_kind == "노선 운행 제외":
        op = DeactivateRoute(chosen("deactivate_route"))
    else:
        op = ChangeDemand(chosen("demand_supplier"), int(s.demand_value))
    set_draft(session_draft().add(op, base))


def on_save() -> None:
    """두 번 누름이나 예전 화면의 버튼으로 같은 revision을 두 번 저장하지 않도록 저장 직전에 다시 확인한다."""
    d, plans_ = session_draft(), st.session_state.saved_plans
    if not d.can_save or saved_id(plans_, sido.key, d.revision) is not None:
        return
    plan_id = next_plan_id(plans_)
    name = st.session_state.get("save_name", "").strip() or plan_id
    plans_.append(save_snapshot(draft_snapshot(base, d, sido.key), plan_id, name, datetime.now().strftime("%H:%M")))
    st.session_state.save_name = ""


def on_demand_supplier() -> None:
    st.session_state.demand_value = preview.suppliers[chosen("demand_supplier")].base_demand


# ---- 맨 위 줄 ----
status = draft.status
bg, fg = STATUS_COLORS[status]
with title_row:
    st.html(pill(status_label(status), bg, fg), width="content")
    st.caption(f"저장됨 · {saved_as}" if saved_as else "저장 가능" if draft.can_save else "저장 잠김", width="content")
    ai_toggle()
main, side = ai_columns()
if side is not None:
    snapshots = {BASELINE_ID: baseline_snapshot(base, sido.key), DRAFT_ID: draft_snapshot(base, draft, sido.key)}
    ai_panel(side, AIContext("simulation", sido.key, sido.name, snapshots, (DRAFT_ID,), None, rules))
with main:
    notice()
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.caption("예시 사례", width="content")
        for name in PRESETS:
            st.button(preset_label(name), key=f"preset_{name}", on_click=on_preset, args=(name,))
        st.space("stretch")
        st.button("Undo", key="undo", disabled=not draft.operations, on_click=lambda: set_draft(session_draft().undo()))
        st.button("초기화", key="reset", disabled=not draft.operations, on_click=lambda: set_draft(session_draft().reset()))
        savable = draft.can_save and saved_as is None
        st.text_input("이름", key="save_name", label_visibility="collapsed", placeholder=f"이름 (비우면 {next_plan_id(saved)})",
                      disabled=not savable, width=180)
        st.button(f"저장됨 · {saved_as}" if saved_as else "저장", key="save", disabled=not savable, on_click=on_save)

    # ---- 위: 변경 작업 | 전체 경로도 | 노선 현황 ----
    edit_col, map_col, route_col = st.columns([1, 1.8, 1.2], gap="medium")
    active_ids = [r.route_id for r in preview.routes if r.active]
    selected = target = None
    restore_ids("sim_from_route", "move_supplier", "move_target", "deactivate_route", "demand_supplier")

    with edit_col:
        section_header("변경 작업")
        kind = st.radio("작업 종류", OP_KINDS, key="op_kind", label_visibility="collapsed")
        if kind == "업체 재배정":
            sources = [r.route_id for r in preview.routes if r.supplier_ids]
            if st.session_state.get("sim_from_route") not in sources:
                st.session_state.sim_from_route = sources[0]
            source = st.selectbox("출발 노선", sources, key="sim_from_route", format_func=route_label)
            selected = st.selectbox("업체", plans[source].supplier_ids, key="move_supplier", format_func=supplier_label)
            target = st.selectbox("대상 노선", [rid for rid in active_ids if rid != source], key="move_target",
                                  format_func=target_label)
            if target is not None:
                near, dist = nearest_supplier(base, selected, plans[target])
                where = f"{target}의 가장 가까운 업체({near})" if near else f"{target}에 업체가 없어 FC"
                st.caption(f"{selected}에서 {where}까지 거리 {dist:.2f} · 실행 전 가늠값")
            ready = target is not None
        elif kind == "노선 운행 제외":
            target = st.selectbox("운행 제외할 노선", active_ids, key="deactivate_route", format_func=route_label)
            if target is not None and plans[target].supplier_ids:
                st.caption(f"남은 업체 {len(plans[target].supplier_ids)}곳은 다른 노선으로 옮겨야 검증을 통과합니다.")
            ready = target is not None
        else:
            selected = st.selectbox("업체", sorted(base.suppliers), key="demand_supplier", on_change=on_demand_supplier,
                                    format_func=demand_supplier_label)
            if "demand_value" not in st.session_state:
                st.session_state.demand_value = preview.suppliers[selected].base_demand
            value = st.number_input("새 물량", min_value=0, max_value=capacity, step=1, key="demand_value")
            original = base.suppliers[selected].base_demand
            change = f" ({(value - original) * 100 / original:+.1f}%)" if original else ""
            st.caption(f"원래 물량 {original} → {value}{change}")
            ready = True
        st.button("변경 추가", key="add_op", type="primary", disabled=not ready, on_click=on_add)

        section_header("변경 이력")
        html_block("".join(f"<div>{i}. {describe(op)}</div>" for i, op in enumerate(draft.operations, start=1))
                   or f'<span style="color:{MUTED_INK}">아직 변경이 없습니다.</span>')

    computed = current and result.kpis is not None
    shown = result.replay.routes if computed else preview.routes  # 실행 뒤에는 계산한 방문 순서

    with map_col:
        section_header("전체 경로도", "" if computed else "선은 기존 경로 · 점 색은 현재 배정",
                       "점선 기존 · 실선 예상" if computed else "실행하면 바뀐 노선의 새 경로가 그려집니다")
        st.plotly_chart(plan_map(preview.suppliers, base.routes, shown, computed, rules, selected, target),
                        width="stretch", config={"displayModeBar": False, "scrollZoom": True})

    with route_col:
        section_header("노선 현황", "" if computed else "적재는 바로 계산 · 시간·경로 미검증")
        rows = []
        for r in shown:
            before = baseline_routes.loc[r.route_id]
            ids = " ".join(sid if original_route[sid] == r.route_id
                           else f'<span style="background:{NEW_BG};border-radius:3px;padding:0 3px">{sid}</span>'
                           for sid in r.supplier_ids)
            removed = [sid for sid in before_plans[r.route_id].supplier_ids if sid not in r.supplier_ids]
            gone = " ".join(f'<span style="color:{MUTED_INK};text-decoration:line-through">({sid})</span>' for sid in removed)
            head = f'<b>{r.route_id}</b> <span style="color:{SUB_INK}">{region[r.route_id]}</span>'
            if not r.active:
                rows.append(f'<div style="color:{MUTED_INK}">{head} <span style="text-decoration:line-through">운행 제외</span>'
                            f' · 남은 업체 {len(r.supplier_ids)}곳 {ids}<div>{gone}</div></div>')
                continue
            load = load_of(r.route_id)
            util = utilization_pct(load, capacity)
            band = load_band(util, rules)
            badge = status_badges([LOAD_BAND_STATUS[band]] if band in LOAD_BAND_STATUS else [])
            warn = (f'<div style="color:{RED};font-size:12px">업체 {len(r.supplier_ids)}곳 · 운행 제외하거나 업체를 '
                    f'{rules.min_suppliers_per_route}곳 이상으로</div>'
                    if len(r.supplier_ids) < rules.min_suppliers_per_route else "")
            rows.append(f'<div>{head} {badge}<div style="display:flex;align-items:center;gap:8px">'
                        f'{load_bar(band, util)}<span style="white-space:nowrap">{before.utilization_pct:.1f}% → '
                        f'<b>{util:.1f}%</b> · {load}</span></div><div>{ids or "업체 없음"} {gone}</div>{warn}</div>')
        leftover = sum(len(r.supplier_ids) for r in preview.routes if not r.active)
        html_block('<div style="display:flex;flex-direction:column;gap:10px">' + "".join(rows) + "</div>"
                   f'<div style="margin-top:8px;color:{SUB_INK}">미배정 업체 {leftover}곳'
                   + (" (운행 제외 노선에 남음)" if leftover else "") + "</div>")
        st.button("시뮬레이션 실행", key="run", type="primary", disabled=current or not draft.operations,
                  on_click=lambda: set_draft(session_draft().run(base)))

    # ---- 아래: 결과 ----
    st.divider()
    if result is None:
        st.info("시뮬레이션 실행을 누르면 결과가 나옵니다.")
        st.stop()
    if not current:
        st.warning("이전 입력의 결과 · 현재안 미검증. 시뮬레이션 실행을 다시 누르세요.")
    replay = result.replay

    if result.kpis is None:
        section_header("결과")
        html_block("해를 찾지 못한 노선이 있어 거리·비용을 계산하지 않았습니다.<br>"
                   + "<br>".join(f"{rid} · {ROUTE_RESULT_TEXT[r.status]}" + (f" · {html.escape(r.detail)}" if r.detail else "")
                                 for rid, r in replay.route_results.items() if r.status != "FOUND"))
    else:
        deltas = route_deltas(base, result)
        section_header("손댄 노선 전후", "기존 → 예상")
        lines = []
        for d in deltas:
            if not d.active:
                lines.append(f"<b>{d.route_id}</b> 운행 제외 · 거리 {d.distance[0]:.2f} → 0 · 적재율 {d.utilization[0]:.1f}% → -")
                continue
            warn = (f' <span style="color:{RED};font-weight:600">동선 확인 필요</span>' if d.detour else "")
            lines.append(
                f"<b>{d.route_id}</b>{warn}<br>"
                f"거리 {d.distance[0]:.2f} → {d.distance[1]:.2f} ({d.distance_ratio:.2f}배) · "
                f"운행 시간 {to_duration(d.duration[0], rules)} → {to_duration(d.duration[1], rules)} "
                f"({d.duration_ratio:.2f}배) · FC 복귀 {to_clock(d.return_time[0], rules)} → "
                f"{to_clock(d.return_time[1], rules)} ({signed_duration(d.return_time[1] - d.return_time[0])}) · "
                f"적재율 {d.utilization[0]:.1f}% → {d.utilization[1]:.1f}%")
        html_block("<br>".join(lines) or "기존과 달라진 노선이 없습니다.")
        st.caption(f"동선 확인 필요: 노선 거리나 운행 시간이 기존의 {rules.detour_alert_ratio:g}배 이상. "
                   "검증 결과와 저장 가능 여부는 바꾸지 않는 표시입니다.")

        section_header("전체 비교")
        c = comparison if current else compare(base, result)
        st.table(pd.DataFrame(
            [[f"{c.before['vehicles_used']}", f"{c.before['total_distance']:.2f}", f"{c.before['total_cost']:.2f}",
              f"{c.before['overall_utilization_pct']:.1f}%"],
             [f"{c.after['vehicles_used']}", f"{c.after['total_distance']:.2f}", f"{c.after['total_cost']:.2f}",
              f"{c.after['overall_utilization_pct']:.1f}%"],
             [f"{c.diff('vehicles_used'):+d}", f"{c.diff('total_distance'):+.2f}",
              f"{c.cost_diff:+.2f} ({c.cost_pct:+.1f}%)", f"{c.diff('overall_utilization_pct'):+.1f}%p"]],
            index=["기존", "예상", "차이"], columns=["운행 차량", "총 거리 (예상)", "예상 총비용", "전체 적재율"]))
        resolved, new = risk_changes(base, result)
        lines = [f"비교 조건{'' if current else '(이전 입력)'}: 업체별 수요 {'동일' if c.same_demand else '다름'}"
                 f" · 운영 규칙·비용 기준 기존과 같음 · 검증 기존 통과 / 예상 {status_label(result.status) if current else STATUS_TEXT['DRAFT']}"]
        if c.demand_changes:
            lines.append(demand_text(c))
        if current and result.status == "VALIDATED":
            lines.append(f"<b>{outcome_text(c)}</b>")
        elif result.status != "VALIDATED":
            lines.append("검증을 통과하지 못한 안이라 위 값은 미리보기입니다.")
        lines.append(f'<span style="color:{GREEN}">해소된 위험</span>: '
                     + (", ".join(f"{rid} {RISK_TEXT[risk]}" for rid, risk in resolved) or "없음"))
        lines.append(f'<span style="color:{RED}">새로 생긴 위험</span>: '
                     + (", ".join(f"{rid} {RISK_TEXT[risk]}" for rid, risk in new) or "없음"))
        if any(d.detour for d in deltas):
            lines.append(f'<span style="color:{RED}">동선 확인 필요</span>: '
                         + ", ".join(d.route_id for d in deltas if d.detour))
        html_block("<br>".join(lines))
        st.caption("기준 버전: " + " · ".join(base.baseline.versions))

    timeline_tab, change_tab, check_tab = st.tabs(["타임라인", "노선 변경", "제약 검사"])

    with timeline_tab:
        if result.kpis is None:
            st.caption("해를 찾지 못한 노선이 있어 타임라인이 없습니다.")
        else:
            after_routes = result.kpis[0].set_index("route_id")
            for d in deltas:
                if not d.active:
                    st.caption(f"{d.route_id}는 운행 제외되어 예상 타임라인이 없습니다.")
                    continue
                left, right = st.columns(2, gap="medium")
                with left:
                    section_header(f"{d.route_id} · 기존")
                    st.plotly_chart(route_timeline(base.baseline.stops, baseline_routes.loc[d.route_id], rules),
                                    width="stretch", config={"displayModeBar": False})
                with right:
                    section_header(f"{d.route_id} · 예상")
                    st.plotly_chart(route_timeline(result.kpis[1], after_routes.loc[d.route_id], rules),
                                    width="stretch", config={"displayModeBar": False})

    with change_tab:
        moves = moved_suppliers(base.routes, replay.routes)
        order_lines = [f"{r.route_id}: {' → '.join(before_plans[r.route_id].supplier_ids)}  ⇒  "
                       + ("운행 제외" if not r.active else " → ".join(r.supplier_ids) or "업체 없음")
                       for r in replay.routes if r != before_plans[r.route_id]]
        html_block(
            "<b>노선을 옮긴 업체</b><br>" + ("<br>".join(f"{sid} {a} → {b}" for sid, a, b in moves) or "없음")
            + "<br><br><b>물량을 바꾼 업체</b><br>"
            + ("<br>".join(f"{sid} {a} → {b}" for sid, a, b in demand_changes(base, replay.suppliers)) or "없음")
            + "<br><br><b>방문 순서 (기존 ⇒ 예상)</b><br>" + ("<br>".join(order_lines) or "변화 없음"))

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
                        else f'<span style="color:{GREEN};font-weight:600">통과</span>')
                detail = "; ".join(" ".join(x for x in (v.route_id, v.supplier_id, v.detail) if x) for v in found)
                lines.append(f"{code} {name} · {mark}" + (f" · {html.escape(detail)}" if detail else ""))
            lines.append(f'<span style="color:{MUTED_INK}">V04 상차 소요·V05 이동·대기는 시각 계산식으로 보장됩니다.</span>')
        if result.kpis is not None:
            lines.append("<br><b>노선별 FC 마감 여유 · 가장 작은 상차 시작 여유</b>")
            for r in result.kpis[0].itertuples():
                pickup = "-" if pd.isna(r.min_pickup_slack) else to_duration(r.min_pickup_slack, rules)  # 방문 없는 노선
                negative = r.fc_slack < 0 or r.min_pickup_slack < 0
                lines.append(f'<span style="color:{RED if negative else INK}">{r.route_id} · FC 마감 여유 '
                             f'{to_duration(r.fc_slack, rules)} · 상차 시작 여유 {pickup}</span>')
        html_block("<br>".join(lines))
