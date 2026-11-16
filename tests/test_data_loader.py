import hashlib
import subprocess
from pathlib import Path

from core.data_loader import (Supplier, load_rules, load_sidos, load_suppliers_csv, parse_solomon, sido_suppliers,
                              write_suppliers_csv)

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/c101.txt"
RAW_SHA256 = "bb9cc415285b1f18ed5ba1428c1caa9e31e880c72c7561587b061266229cf077"


def test_raw_file_is_unchanged():
    assert hashlib.sha256(RAW.read_bytes()).hexdigest() == RAW_SHA256


def test_raw_file_is_excluded_from_line_ending_conversion():
    out = subprocess.run(["git", "check-attr", "text", "--", "data/raw/c101.txt"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert out.strip().endswith("text: unset")


def test_parse_solomon_reads_fc_and_all_100_suppliers():
    depot, suppliers = parse_solomon(RAW)
    assert (depot.x, depot.y, depot.due) == (40, 50, 1236)
    assert [s.supplier_id for s in suppliers] == [f"S{i:02d}" for i in range(1, 101)]
    assert suppliers[-1].supplier_id == "S100"
    assert suppliers[0] == Supplier("S01", 45, 68, 10, 912, 967, 90)
    assert sum(s.base_demand for s in suppliers[:25]) == 460


def test_sido_file_defines_three_disjoint_sidos():
    sidos = load_sidos(ROOT / "data/config/sido.json")
    assert [(s.key, s.name, s.first_route_no, s.fc_sigungu) for s in sidos] == [
        ("seoul", "서울", 1, "영등포구"), ("gyeonggi", "경기", 7, "의정부시"), ("gyeongnam", "경남", 13, "진주시")]
    numbers = [n for s in sidos for n in s.customers]
    assert len(numbers) == len(set(numbers)) == 80
    assert sidos[0].customers == tuple(range(1, 26))
    assert sidos[2].customers == (70, 71, 73, *range(76, 101))
    for s in sidos:
        assert len({c.sigungu for c in s.candidates}) == len(s.candidates) >= 6
        assert all(c.sido == s.name for c in s.candidates)


def test_sido_suppliers_picks_customer_numbers():
    _, raw = parse_solomon(RAW)
    gyeongnam = load_sidos(ROOT / "data/config/sido.json")[2]
    got = sido_suppliers({s.supplier_id: s for s in raw}, gyeongnam)
    assert sorted(got) == sorted(["S70", "S71", "S73"] + [f"S{n}" for n in range(76, 101)])


def test_rules_fc_matches_raw_depot():
    depot, _ = parse_solomon(RAW)
    rules = load_rules(ROOT / "data/config/operational_rules.json")
    assert (rules.fc_x, rules.fc_y, rules.fc_deadline) == (depot.x, depot.y, depot.due)
    assert rules.capacity_candidates == (110, 120, 130, 140, 150)


def test_rules_have_virtual_clock_settings():
    rules = load_rules(ROOT / "data/config/operational_rules.json")
    assert (rules.display_clock_start, rules.display_seconds_per_time_unit) == ("06:00", 30)


def test_suppliers_csv_round_trip_keeps_korean_addresses(tmp_path):
    s = Supplier("S01", 45, 68, 10, 912, 967, 90, sido="서울", sigungu="마포구")
    write_suppliers_csv([s], tmp_path / "suppliers.csv")
    assert "마포구" in (tmp_path / "suppliers.csv").read_bytes().decode("utf-8")
    assert load_suppliers_csv(tmp_path / "suppliers.csv") == {"S01": s}


def test_rules_have_detour_alert_ratio():
    assert load_rules(ROOT / "data/config/operational_rules.json").detour_alert_ratio == 1.5
