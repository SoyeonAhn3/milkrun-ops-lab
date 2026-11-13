import hashlib
import subprocess
from pathlib import Path

from core.data_loader import Supplier, load_rules, load_suppliers_csv, parse_solomon, write_suppliers_csv

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/c101.txt"
RAW_SHA256 = "bb9cc415285b1f18ed5ba1428c1caa9e31e880c72c7561587b061266229cf077"


def test_raw_file_is_unchanged():
    assert hashlib.sha256(RAW.read_bytes()).hexdigest() == RAW_SHA256


def test_raw_file_is_excluded_from_line_ending_conversion():
    out = subprocess.run(["git", "check-attr", "text", "--", "data/raw/c101.txt"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert out.strip().endswith("text: unset")


def test_parse_solomon_reads_fc_and_first_25_suppliers():
    depot, suppliers = parse_solomon(RAW)
    assert (depot.x, depot.y, depot.due) == (40, 50, 1236)
    assert [s.supplier_id for s in suppliers] == [f"S{i:02d}" for i in range(1, 26)]
    assert suppliers[0] == Supplier("S01", 45, 68, 10, 912, 967, 90)
    assert sum(s.base_demand for s in suppliers) == 460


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
