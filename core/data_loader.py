"""원본 Solomon 파일, 운영 규칙, 업체 CSV를 읽고 쓴다."""
import csv
import json
from dataclasses import astuple, dataclass, fields
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class Supplier:
    supplier_id: str
    x: float
    y: float
    base_demand: int
    pickup_ready: float
    pickup_due: float
    service_duration: float
    sido: str = ""
    sigungu: str = ""


@dataclass(frozen=True)
class Depot:
    x: float
    y: float
    due: float


@dataclass(frozen=True)
class OperationRules:
    fc_x: float
    fc_y: float
    departure_time: float
    fc_deadline: float
    max_duration: float
    distance_time_rule: str
    max_active_routes: int
    min_suppliers_per_route: int
    fixed_cost: float
    cost_per_distance: float
    underload_below_pct: float
    capacity_risk_from_pct: float
    deadline_slack_alert: float
    detour_alert_ratio: float  # 시뮬레이션: 노선 거리·운행 시간이 이 배수 이상 늘면 동선 확인 경고
    display_clock_start: str
    display_seconds_per_time_unit: float
    capacity_candidates: tuple[int, ...]
    preferred_capacity: int
    baseline_version: str
    constraints_version: str
    cost_model_version: str


@dataclass(frozen=True)
class AddressCandidate:
    """가상 배치 주소 후보. bearing_deg는 FC 기준 방향(동쪽 0°, 반시계 방향)."""
    sido: str
    sigungu: str
    bearing_deg: float


SUPPLIER_COLUMNS = tuple(f.name for f in fields(Supplier))


def _numeric_row(line: str) -> list[float] | None:
    """원본의 데이터 줄(숫자 7개)이면 숫자 목록, 아니면 None."""
    parts = line.split()
    if len(parts) != 7:
        return None
    try:
        return [float(p) for p in parts]
    except ValueError:
        return None


def parse_solomon(path: Path, n_customers: int = 25) -> tuple[Depot, list[Supplier]]:
    rows = [r for r in map(_numeric_row, path.read_text(encoding="utf-8").splitlines()) if r]
    depot_row, customer_rows = rows[0], rows[1:1 + n_customers]
    depot = Depot(x=depot_row[1], y=depot_row[2], due=depot_row[5])
    suppliers = [
        Supplier(f"S{int(no):02d}", x, y, int(demand), ready, due, service)
        for no, x, y, demand, ready, due, service in customer_rows
    ]
    return depot, suppliers


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_rules(path: Path) -> OperationRules:
    data = read_json(path)
    data["capacity_candidates"] = tuple(data["capacity_candidates"])
    return OperationRules(**data)


def load_address_candidates(path: Path) -> list[AddressCandidate]:
    data = read_json(path)
    return [AddressCandidate(**c) for c in data["candidates"]]


def write_suppliers_csv(suppliers: Iterable[Supplier], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(SUPPLIER_COLUMNS)
        writer.writerows(astuple(s) for s in suppliers)


def load_suppliers_csv(path: Path) -> dict[str, Supplier]:
    types = {f.name: f.type for f in fields(Supplier)}
    with path.open(encoding="utf-8", newline="") as f:
        suppliers = [Supplier(**{k: types[k](v) for k, v in row.items()}) for row in csv.DictReader(f)]
    return {s.supplier_id: s for s in suppliers}
