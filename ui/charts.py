"""경로도와 방문 순서 타임라인(Plotly). 노선 상세의 단일 노선 경로도·타임라인, 시뮬레이션의 전체 노선 경로도.

시각 글자는 core/virtual_clock.py로 만든다.
"""
from typing import Mapping, Sequence

import pandas as pd
import plotly.graph_objects as go

from core.constraint_validator import RoutePlan
from core.data_loader import OperationRules, Supplier
from core.virtual_clock import to_clock, to_clock_range, to_duration

ACCENT = "#256abf"
INK = "#1a1a19"
MUTED_INK = "#52514e"
OTHER_SUPPLIER = "#c9c8c2"
GRID = "#ecebe6"
TRAVEL = "#8a8984"
WAIT, WAIT_LINE = "#ecebe6", "#d6d5d0"
PICKUP_WINDOW = "#dbe6f5"
FONT = dict(family="Noto Sans KR, sans-serif", color=INK, size=12)
TICK_STEP = 240  # 2시간
# 노선 색. 시도 안의 노선 순서대로 다시 쓴다(노선 번호 시작이 1·7·13)
ROUTE_COLORS = ("#256abf", "#d9822b", "#2f9e6e", "#a8489a", "#c43c3c", "#5b6b80")


def route_color(route_id: str) -> str:
    return ROUTE_COLORS[(int(route_id[1:]) - 1) % len(ROUTE_COLORS)]


def _layout(fig: go.Figure, height: int) -> None:
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=8, b=8), font=FONT, plot_bgcolor="#ffffff", paper_bgcolor="#ffffff",
        legend=dict(orientation="h", yanchor="top", y=-0.08, x=0, font=dict(color=MUTED_INK)),
        hoverlabel=dict(font_family=FONT["family"]),
    )


def route_map(stops: pd.DataFrame, route_id: str, rules: OperationRules, show_others: bool) -> go.Figure:
    own = stops[stops.route_id == route_id]
    fc_x, fc_y = rules.fc_x, rules.fc_y
    fig = go.Figure()
    if show_others:
        others = stops[stops.route_id != route_id]
        fig.add_scatter(
            name="주변 다른 노선 업체", x=others.x, y=others.y, mode="markers+text",
            text=list(others.supplier_id), textposition="top center",
            textfont=dict(color=MUTED_INK, size=10, family=FONT["family"]),
            marker=dict(size=11, color=[route_color(r) for r in others.route_id], line=dict(color="#ffffff", width=2)),
            hovertext=[f"{s.supplier_id} · {s.route_id}" for s in others.itertuples()],
            hovertemplate="%{hovertext}<extra></extra>",
        )
    fig.add_scatter(
        name="경로", x=[fc_x, *own.x, fc_x], y=[fc_y, *own.y, fc_y], mode="lines",
        line=dict(color=ACCENT, width=2), hoverinfo="skip", showlegend=False,
    )
    fig.add_scatter(
        name="이 노선 업체", x=own.x, y=own.y, mode="markers+text", text=[str(s) for s in own.seq],
        textposition="middle center", textfont=dict(color="#ffffff", size=12, family=FONT["family"]),
        marker=dict(size=24, color=ACCENT, line=dict(color="#ffffff", width=2)),
        hovertext=[f"{s.supplier_id}<br>수요 {s.demand}<br>상차 가능 {to_clock_range(s.pickup_ready, s.pickup_due, rules)}"
                   for s in own.itertuples()],
        hovertemplate="%{hovertext}<extra></extra>",
    )
    fig.add_scatter(
        name="FC", x=[fc_x], y=[fc_y], mode="markers+text", text=["FC"], textposition="bottom center",
        marker=dict(size=16, symbol="square", color=INK, line=dict(color="#ffffff", width=2)),
        hovertemplate="FC<extra></extra>",
    )
    xs, ys = [*own.x, fc_x], [*own.y, fc_y]
    pad = max(4.0, 0.3 * max(max(xs) - min(xs), max(ys) - min(ys)))  # 주변 업체가 조금 보이게
    axis = dict(showgrid=True, gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED_INK, size=10))
    fig.update_xaxes(range=[min(xs) - pad, max(xs) + pad], **axis)
    fig.update_yaxes(range=[min(ys) - pad, max(ys) + pad], scaleanchor="x", scaleratio=1, **axis)
    _layout(fig, height=420)
    fig.update_layout(dragmode="pan")
    return fig


def route_timeline(stops: pd.DataFrame, route: pd.Series, rules: OperationRules) -> go.Figure:
    """route는 노선 ID를 이름으로 가진 BaselineReport.routes 행(routes.set_index("route_id").loc[rid])."""
    own = stops[stops.route_id == route.name]
    vehicle = f"차량 {route.vehicle_id}"
    rows = [vehicle] + [f"{s} 상차 가능" for s in own.supplier_id]

    travel_starts = [rules.departure_time, *own.departure]
    travel_ends = [*own.arrival, route.return_time]
    waits = own[own.wait > 0]

    fig = go.Figure()
    fig.add_bar(
        name="이동", orientation="h", y=[vehicle] * len(travel_starts), base=travel_starts,
        x=[e - s for s, e in zip(travel_starts, travel_ends)], width=0.08, marker_color=TRAVEL,
        hovertext=[f"이동 {to_clock_range(s, e, rules)}" for s, e in zip(travel_starts, travel_ends)],
    )
    if len(waits):
        fig.add_bar(
            name="대기", orientation="h", y=[vehicle] * len(waits), base=list(waits.arrival), x=list(waits.wait),
            width=0.6, marker=dict(color=WAIT, line=dict(color=WAIT_LINE, width=1)),
            text=[f"대기 {to_duration(w, rules)}" for w in waits.wait], textposition="inside",
            insidetextanchor="middle", textfont=dict(color=INK),
            hovertext=[f"{s.supplier_id} 앞 대기 {to_clock_range(s.arrival, s.service_start, rules)}"
                       f" ({to_duration(s.wait, rules)})" for s in waits.itertuples()],
        )
    fig.add_bar(
        name="상차 가능 시간", orientation="h", y=rows[1:], base=list(own.pickup_ready),
        x=list(own.pickup_due - own.pickup_ready), width=0.7, marker_color=PICKUP_WINDOW,
        hovertext=[f"{s.supplier_id} 상차 가능 {to_clock_range(s.pickup_ready, s.pickup_due, rules)}"
                   for s in own.itertuples()],
    )
    pickups = list(own.itertuples())
    fig.add_bar(
        name="상차", orientation="h", y=[vehicle] * len(pickups) + rows[1:],
        base=[s.service_start for s in pickups] * 2, x=[s.departure - s.service_start for s in pickups] * 2,
        width=[0.6] * len(pickups) + [0.3] * len(pickups), marker_color=ACCENT,
        text=[s.supplier_id for s in pickups] + [""] * len(pickups), textposition="inside",
        insidetextanchor="middle", textfont=dict(color="#ffffff"),
        hovertext=[f"{s.supplier_id} 상차 {to_clock_range(s.service_start, s.departure, rules)}" for s in pickups] * 2,
    )
    fig.update_traces(hovertemplate="%{hovertext}<extra></extra>")

    deadline = rules.fc_deadline
    fig.add_shape(type="line", x0=deadline, x1=deadline, y0=0, y1=1, yref="paper", line=dict(color=INK, width=2))
    fig.add_annotation(
        x=route.return_time, y=vehicle, text=f"복귀 {to_clock(route.return_time, rules)}<br>여유 {to_duration(route.fc_slack, rules)}",
        showarrow=False, xanchor="left", yanchor="middle", xshift=6, align="left", font=dict(color=INK, size=12),
    )
    tickvals = [t for t in range(int(rules.departure_time), int(deadline), TICK_STEP) if deadline - t >= TICK_STEP / 2]
    fig.update_xaxes(
        range=[rules.departure_time, deadline + 8], tickvals=[*tickvals, deadline],
        ticktext=[*(to_clock(t, rules) for t in tickvals), f"마감 {to_clock(deadline, rules)}"],
        showgrid=True, gridcolor=GRID, zeroline=False, side="top", tickfont=dict(color=MUTED_INK),
    )
    fig.update_yaxes(categoryorder="array", categoryarray=rows, autorange="reversed", tickfont=dict(color=INK))
    fig.update_layout(barmode="overlay", bargap=0)
    _layout(fig, height=110 + 44 * len(rows))
    fig.update_layout(margin_r=56)  # 마감 눈금 글자가 잘리지 않게
    return fig


def plan_map(suppliers: Mapping[str, Supplier], baseline: Sequence[RoutePlan], current: Sequence[RoutePlan],
             computed: bool, rules: OperationRules, selected: str | None = None, target: str | None = None) -> go.Figure:
    """전체 노선 경로도. 업체 점은 현재 배정 노선 색이다.

    computed=False(실행 전·현재안 미검증): 운행 노선의 Baseline 경로만 선으로 그린다. 미리보기 순서는 계산한 경로가 아니다.
    computed=True: 바뀐 노선은 기존(Baseline) 점선과 예상 실선을 겹치고, 운행 제외 노선은 기존 점선만 남긴다.
    """
    fc = (rules.fc_x, rules.fc_y)
    before = {r.route_id: r for r in baseline}
    fig = go.Figure()

    def path(plan: RoutePlan, name: str, dash: str | None, width: float) -> None:
        pts = [fc, *((suppliers[s].x, suppliers[s].y) for s in plan.supplier_ids), fc]
        fig.add_scatter(name=name, x=[p[0] for p in pts], y=[p[1] for p in pts], mode="lines",
                        line=dict(color=route_color(plan.route_id), width=width, dash=dash), hoverinfo="skip")

    for plan in current:
        rid, width = plan.route_id, 4 if plan.route_id == target else 2
        if not computed:
            if plan.active:
                path(before[rid], rid, None, width)
            continue
        if plan == before[rid]:
            path(before[rid], rid, None, width)
            continue
        path(before[rid], f"{rid} 기존", "dash", 1.5)
        if plan.active and plan.supplier_ids:
            path(plan, rid, None, width)

    route_of = {sid: r for r in current for sid in r.supplier_ids}
    ids = sorted(route_of)
    fig.add_scatter(
        name="업체", x=[suppliers[s].x for s in ids], y=[suppliers[s].y for s in ids], mode="markers+text",
        customdata=ids, text=ids, textposition="top center", textfont=dict(size=10, color=MUTED_INK),
        marker=dict(size=[16 if s == selected else 11 for s in ids],
                    color=[route_color(route_of[s].route_id) if route_of[s].active else OTHER_SUPPLIER for s in ids],
                    line=dict(color=[INK if s == selected else "#ffffff" for s in ids],
                              width=[3 if s == selected else 1.5 for s in ids])),
        hovertext=[f"{s} · {route_of[s].route_id} · 물량 {suppliers[s].base_demand}" for s in ids],
        hovertemplate="%{hovertext}<extra></extra>",
    )
    fig.add_scatter(
        name="FC", x=[fc[0]], y=[fc[1]], mode="markers+text", text=["FC"], textposition="bottom center",
        marker=dict(size=16, symbol="square", color=INK, line=dict(color="#ffffff", width=2)),
        hovertemplate="FC<extra></extra>",
    )
    axis = dict(showgrid=True, gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED_INK, size=10))
    fig.update_xaxes(**axis)
    fig.update_yaxes(scaleanchor="x", scaleratio=1, **axis)
    _layout(fig, height=460)
    fig.update_layout(dragmode="pan")
    return fig
