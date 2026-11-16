from pathlib import Path

import pytest

from core.analytics import baseline_report
from core.data_loader import load_rules
from core.simulation import Draft, apply_preset, load_simulation_base
from ui.charts import ROUTE_COLORS, plan_map, route_color, route_map, route_timeline

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data/demo/seoul"
RULES = load_rules(ROOT / "data/config/operational_rules.json")


@pytest.fixture(scope="module")
def report():
    return baseline_report(DEMO, RULES)


def trace(fig, name):
    return next(t for t in fig.data if t.name == name)


def test_route_color_repeats_per_sido_order():
    assert route_color("R07") == route_color("R01") == ROUTE_COLORS[0]
    assert route_color("R18") == route_color("R06") == ROUTE_COLORS[5]


def test_other_suppliers_show_route_color_and_id(report):
    trace_ = trace(route_map(report.stops, "R05", RULES, True), "주변 다른 노선 업체")
    others = report.stops[report.stops.route_id != "R05"]
    assert list(trace_.text) == list(others.supplier_id)
    assert list(trace_.marker.color) == [route_color(r) for r in others.route_id]


def bars(fig, name, row):
    """그 trace·줄의 막대를 [시작, 길이, 시작, 길이, …]로."""
    return [v for t in fig.data if t.name == name
            for b, x, y in zip(t.base, t.x, t.y) if y == row for v in (b, x)]


def test_route_map_numbers_stops_in_visit_order(report):
    fig = route_map(report.stops, "R05", report.rules, show_others=True)
    stops = trace(fig, "이 노선 업체")
    assert list(stops.text) == ["1", "2", "3"]
    assert list(zip(stops.x, stops.y)) == [(28, 55), (28, 52), (30, 52)]
    assert all(s in stops.hovertext[0] for s in ("S23", "수요 10", "12:06–12:29"))
    assert list(zip(trace(fig, "경로").x, trace(fig, "경로").y)) == [(40, 50), (28, 55), (28, 52), (30, 52), (40, 50)]


def test_route_map_zooms_to_route_and_keeps_scale(report):
    for rid in ("R01", "R02", "R03", "R04", "R05", "R06"):
        fig = route_map(report.stops, rid, report.rules, show_others=True)
        own = report.stops[report.stops.route_id == rid]
        xs, ys = [*own.x, 40], [*own.y, 50]
        (x0, x1), (y0, y1) = fig.layout.xaxis.range, fig.layout.yaxis.range
        assert x0 < min(xs) and x1 > max(xs) and y0 < min(ys) and y1 > max(ys), rid
        assert fig.layout.yaxis.scaleanchor == "x"
    fig = route_map(report.stops, "R05", report.rules, show_others=True)
    assert fig.layout.xaxis.range[1] - fig.layout.xaxis.range[0] < 30   # 전체 업체 범위(15~45)보다 좁게 확대


def test_route_map_other_suppliers_toggle(report):
    assert len(trace(route_map(report.stops, "R05", report.rules, True), "주변 다른 노선 업체").x) == 22
    assert "주변 다른 노선 업체" not in [t.name for t in route_map(report.stops, "R05", report.rules, False).data]


def test_timeline_vehicle_row_matches_stored_times(report):
    route = report.routes.set_index("route_id").loc["R05"]
    fig = route_timeline(report.stops, route, report.rules)
    assert bars(fig, "대기", "차량 V05") == [13, 719]
    assert bars(fig, "상차", "차량 V05") == [732, 90, 825, 90, 917, 90]
    assert bars(fig, "이동", "차량 V05") == pytest.approx([0, 13, 822, 3, 915, 2, 1007, 10.198], abs=1e-3)
    assert bars(fig, "상차 가능 시간", "S23 상차 가능") == [732, 45]
    assert bars(fig, "상차", "S23 상차 가능") == [732, 90]
    ticks = dict(zip(fig.layout.xaxis.tickvals, fig.layout.xaxis.ticktext))
    assert (ticks[0], ticks[240], ticks[1236]) == ("06:00", "08:00", "마감 16:18")


def test_timeline_has_no_empty_wait_bars(report):
    routes = report.routes.set_index("route_id")
    for rid, vehicle in (("R04", "V04"), ("R06", "V06")):
        assert bars(route_timeline(report.stops, routes.loc[rid], report.rules), "대기", f"차량 {vehicle}") == []


@pytest.fixture(scope="module")
def sim():
    base = load_simulation_base(DEMO, RULES)
    return base, apply_preset("S1", base, Draft()).result.replay.routes


def point_color(fig, sid):
    points = trace(fig, "업체")
    return points.marker.color[list(points.customdata).index(sid)]


def test_plan_map_before_run_draws_baseline_paths_and_recolors_points(sim):
    base, after = sim
    fig = plan_map(base.suppliers, base.routes, after, False, RULES)
    lines = [t for t in fig.data if t.mode == "lines"]
    assert [t.name for t in lines] == ["R01", "R02", "R03", "R04", "R06"]  # S1에서 R05는 운행 제외
    assert all(t.line.dash in (None, "solid") for t in lines)
    assert len(trace(fig, "업체").x) == 25
    assert point_color(fig, "S21") == route_color("R06") and point_color(fig, "S01") == route_color("R01")


def test_plan_map_after_run_overlays_dashed_baseline_for_changed_routes(sim):
    base, after = sim
    fig = plan_map(base.suppliers, base.routes, after, True, RULES)
    names = [t.name for t in fig.data if t.mode == "lines"]
    assert "R06 기존" in names and "R06" in names and "R05 기존" in names and "R05" not in names
    assert names.count("R01") == 1 and "R01 기존" not in names
    assert trace(fig, "R06 기존").line.dash == "dash"
    r06 = trace(fig, "R06")
    assert list(zip(r06.x[1:-1], r06.y[1:-1])) == [(base.suppliers[s].x, base.suppliers[s].y)
                                                   for s in after[5].supplier_ids]


def test_plan_map_highlights_selected_supplier_and_target(sim):
    base, _ = sim
    fig = plan_map(base.suppliers, base.routes, base.routes, False, RULES, selected="S13", target="R05")
    points = trace(fig, "업체")
    widths = list(points.marker.line.width)
    i = list(points.customdata).index("S13")
    assert widths[i] > max(w for j, w in enumerate(widths) if j != i)
    assert trace(fig, "R05").line.width == 4 and trace(fig, "R01").line.width == 2
