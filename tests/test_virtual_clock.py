import json
from pathlib import Path

from core.data_loader import load_rules
from core.virtual_clock import to_clock, to_clock_range, to_duration, to_exact_duration

ROOT = Path(__file__).resolve().parents[1]
RULES = load_rules(ROOT / "data/config/operational_rules.json")


def test_to_clock_rounds_half_minutes_up(make_rules):
    r = make_rules()
    assert [to_clock(t, r) for t in (0, 13, 732, 777, 1017.198, 1236)] == \
        ["06:00", "06:07", "12:06", "12:29", "14:29", "16:18"]


def test_to_duration(make_rules):
    r = make_rules()
    assert [to_duration(d, r) for d in (719, 45, 0, 90, 218.802, 1017.198, 1236)] == \
        ["6시간 0분", "23분", "0분", "45분", "1시간 49분", "8시간 29분", "10시간 18분"]


def test_to_exact_duration_keeps_seconds(make_rules):
    r = make_rules()
    assert [to_exact_duration(d, r) for d in (15, 90, 1236)] == ["7분 30초", "45분", "10시간 18분"]


def test_to_clock_range(make_rules):
    assert to_clock_range(732, 777, make_rules()) == "12:06–12:29"


def test_rounding_never_reverses_order(make_rules):
    r = make_rules()
    clocks = [to_clock(i / 8, r) for i in range(1236 * 8 + 1)]
    assert clocks == sorted(clocks)


def test_baseline_return_and_slack_display():
    baseline = json.loads((ROOT / "data/demo/seoul/baseline_routes.json").read_text(encoding="utf-8"))
    expected = {"R01": ("14:33", "1시간 45분"), "R02": ("12:11", "4시간 7분"), "R03": ("12:34", "3시간 44분"),
                "R04": ("10:27", "5시간 51분"), "R05": ("14:29", "1시간 49분"), "R06": ("08:31", "7시간 47분")}
    assert {r["route_id"]: (to_clock(r["return_time"], RULES), to_duration(RULES.fc_deadline - r["return_time"], RULES))
            for r in baseline["routes"]} == expected


def test_negative_duration_has_minus_sign():
    assert to_duration(-24, RULES) == "−12분"
    assert to_duration(-150, RULES) == "−1시간 15분"
    assert to_duration(-0.4, RULES) == "0분"
