"""저장안: Baseline·편집 중인 안·저장한 안을 같은 모양의 바뀌지 않는 묶음(PlanSnapshot)으로 다룬다.

저장안은 화면 세션에 오래 남는다. 앱이 켜진 채 코드가 바뀌면 Streamlit은 모듈만 다시 읽으므로, 묶음에는
우리 클래스의 인스턴스(조작 등)를 두지 않고 JSON으로 옮길 수 있는 값만 둔다. 조작은 JSON 사전으로 두고
다시 편집할 때 지금 코드의 조작으로 되살린다. 표는 레코드 목록이라 저장 뒤 계산 코드가 바뀌어도 숫자가 그대로다.
"""
import csv
import io
import json
from dataclasses import asdict, dataclass, replace
from typing import Sequence

import pandas as pd

from core.constraint_validator import RoutePlan
from core.reassignment import assign, operation_from_json, operation_to_json
from core.simulation import Comparison, Draft, SimulationBase, moved_suppliers, start_from

BASELINE_ID = "Baseline"
DRAFT_ID = "draft"
# 상태 → 화면·AI·내려받기의 글
STATUS_TEXT = {"DRAFT": "현재안 미검증", "VALIDATED": "실행 가능 · 최적성 미보장", "INVALID": "검증 실패",
               "NO_SOLUTION_FOUND": "실행 가능 여부 미확정", "INFEASIBLE": "현재 배정·제약에서 불가능",
               "ERROR": "계산 오류"}
# 노선 적재 구간·위험 → 화면·AI의 글
ROUTE_STATUS_TEXT = {"NORMAL": "정상", "UNDERLOADED": "저적재", "CAPACITY_RISK": "Capa 위험", "DEADLINE_ALERT": "마감 임박"}
EXPORT_NOTE = "시뮬레이션 예상값 · 비용 지수 · 실제 운행 실적 아님"
COMPARISON_ROWS = ["운행 차량", "총 거리 (예상)", "예상 총비용", "전체 적재율", "바뀐 업체 수 (Baseline 대비)"]


@dataclass(frozen=True)
class PlanSnapshot:
    plan_id: str
    name: str
    sido_key: str
    input_revision: int  # Baseline은 0
    status: str
    saved_at: str | None
    operations: tuple[dict, ...]  # operation_to_json 사전
    routes: tuple[dict, ...]  # {"route_id", "vehicle_id", "supplier_ids": list[str], "active": bool}
    demands: dict[str, int]  # 업체별 실제 물량
    plan_kpis: dict | None  # PLAN_KPIS_SQL 행. 경로 KPI가 없으면 None
    route_rows: tuple[dict, ...]  # ROUTE_KPIS_SQL 행
    stop_rows: tuple[dict, ...]  # STOP_DETAILS_SQL 행
    issues: tuple[str, ...]  # 검증 실패·해 미발견 사유. 통과면 빈 묶음
    versions: tuple[str, str, str]  # baseline, constraints, cost model

    def route_plans(self) -> tuple[RoutePlan, ...]:
        return tuple(RoutePlan(r["route_id"], r["vehicle_id"], tuple(r["supplier_ids"]), r["active"])
                     for r in self.routes)


def _records(df: pd.DataFrame) -> tuple[dict, ...]:
    """NaN(예: 방문 없는 노선의 min_pickup_slack)은 JSON으로 내려받을 수 있게 None으로."""
    return tuple(df.astype(object).where(df.notna(), None).to_dict("records"))


def _routes(routes: Sequence[RoutePlan]) -> tuple[dict, ...]:
    return tuple({"route_id": r.route_id, "vehicle_id": r.vehicle_id, "supplier_ids": list(r.supplier_ids),
                  "active": r.active} for r in routes)


def baseline_snapshot(base: SimulationBase, sido_key: str) -> PlanSnapshot:
    report = base.baseline
    return PlanSnapshot(BASELINE_ID, "현재 운영", sido_key, 0, "VALIDATED", None, (), _routes(base.routes),
                        {sid: s.base_demand for sid, s in base.suppliers.items()}, dict(report.plan),
                        _records(report.routes), _records(report.stops), (), report.versions)


def draft_snapshot(base: SimulationBase, draft: Draft, sido_key: str) -> PlanSnapshot:
    """지금 revision의 편집 중인 안. 실행 결과가 없으면 배정 미리보기, 경로 KPI가 없으면 노선·물량과 사유만."""
    operations = tuple(operation_to_json(op) for op in draft.operations)
    snapshot = PlanSnapshot(DRAFT_ID, "편집 중인 안", sido_key, draft.revision, draft.status, None, operations, (),
                            {}, None, (), (), (), base.baseline.versions)
    result = draft.result
    if result is None or result.input_revision != draft.revision:
        preview = assign(base.routes, draft.operations, base.suppliers)
        return replace(snapshot, routes=_routes(preview.routes),
                       demands={sid: s.base_demand for sid, s in preview.suppliers.items()},
                       issues=("현재 입력은 아직 실행하지 않았습니다",))
    replay = result.replay
    snapshot = replace(snapshot, routes=_routes(replay.routes),
                       demands={sid: s.base_demand for sid, s in replay.suppliers.items()})
    if result.kpis is None:
        return replace(snapshot, issues=tuple(f"{rid} {r.status}" + (f" · {r.detail}" if r.detail else "")
                                              for rid, r in sorted(replay.route_results.items())
                                              if r.status != "FOUND"))
    routes, stops, plan = result.kpis
    return replace(snapshot, plan_kpis=dict(plan), route_rows=_records(routes), stop_rows=_records(stops),
                   issues=tuple(" ".join(x for x in (v.code, v.route_id, v.supplier_id, v.detail) if x)
                                for v in replay.check.violations))


def save_snapshot(snapshot: PlanSnapshot, plan_id: str, name: str, saved_at: str) -> PlanSnapshot:
    if snapshot.status != "VALIDATED":
        raise ValueError(f"only VALIDATED plans can be saved, got {snapshot.status}")
    return replace(snapshot, plan_id=plan_id, name=name, saved_at=saved_at)


def next_plan_id(saved: Sequence[PlanSnapshot]) -> str:
    """세션 안에서 시도와 상관없이 SC-001부터."""
    return f"SC-{len(saved) + 1:03d}"


def saved_id(saved: Sequence[PlanSnapshot], sido_key: str, revision: int) -> str | None:
    """그 시도 Draft의 이 revision을 저장한 안의 ID."""
    return next((s.plan_id for s in saved if s.sido_key == sido_key and s.input_revision == revision), None)


def has_unsaved_edits(draft: Draft, saved: Sequence[PlanSnapshot], sido_key: str) -> bool:
    return bool(draft.operations) and saved_id(saved, sido_key, draft.revision) is None


def draft_from_snapshot(snapshot: PlanSnapshot, base: SimulationBase, draft: Draft) -> Draft:
    """저장안의 조작으로 새 Draft를 만들어 실행한다. 저장안은 바뀌지 않는다."""
    return start_from([operation_from_json(o) for o in snapshot.operations], base, draft)


def plan_label(snapshot: PlanSnapshot) -> str:
    if snapshot.plan_id == BASELINE_ID or snapshot.name == snapshot.plan_id:
        return snapshot.plan_id
    return f"{snapshot.plan_id} {snapshot.name}"


def demand_differences(ref: PlanSnapshot, target: PlanSnapshot) -> tuple[tuple[str, int, int], ...]:
    """(업체, 기준 물량, 대상 물량), 업체 ID 순."""
    return tuple((sid, ref.demands[sid], target.demands[sid]) for sid in sorted(target.demands)
                 if target.demands[sid] != ref.demands[sid])


def compare_snapshots(ref: PlanSnapshot, target: PlanSnapshot) -> Comparison:
    """두 안 비교. 수요 조건은 고른 두 안 사이의 업체별 물량이다(둘 다 저장안일 수 있다)."""
    if ref.plan_kpis is None or target.plan_kpis is None:
        raise ValueError("no route KPIs to compare")
    if ref.sido_key != target.sido_key:
        raise ValueError(f"plans of different sido: {ref.sido_key}, {target.sido_key}")
    changes = demand_differences(ref, target)
    return Comparison(not changes, changes, ref.plan_kpis, target.plan_kpis)


def moved_count(baseline: PlanSnapshot, snapshot: PlanSnapshot) -> int:
    """Baseline 대비 다른 노선으로 옮긴 업체 수(기획서 §4 업체 변경 건수)."""
    return len(moved_suppliers(baseline.route_plans(), snapshot.route_plans()))


def change_summary(baseline: PlanSnapshot, snapshot: PlanSnapshot) -> str:
    """Baseline과 최종 노선·물량의 차이: 운행 제외 → 이동(대상 노선끼리 묶음) → 물량. 옮겼다가 되돌린 업체는 없다."""
    before = {r["route_id"]: r["active"] for r in baseline.routes}
    parts = [f"{r['route_id']} 운행 제외" for r in snapshot.routes if before[r["route_id"]] and not r["active"]]
    moves: dict[str, list[str]] = {}
    for sid, _, to in moved_suppliers(baseline.route_plans(), snapshot.route_plans()):
        moves.setdefault(to, []).append(sid)
    parts += [f"{'·'.join(sids)} → {to}" for to, sids in sorted(moves.items())]
    parts += [f"{sid} 물량 {a} → {b}" for sid, a, b in demand_differences(baseline, snapshot)]
    return " · ".join(parts) or "현재 운영"


def outcome_text(c: Comparison, reference: str = "기존 운영") -> str:
    """성과 문구(기획서 §4.1). 양쪽이 검증을 통과한 비교에만 쓴다."""
    pct = abs(c.cost_pct)
    if c.cost_diff < 0 and c.same_demand:
        return f"노선 통합/업체 재배정으로 시뮬레이션상 예상 운송비 지수 {pct:.1f}% 절감"
    if c.cost_diff < 0:
        return f"변경된 물량 조건에 맞춰 배차를 조정한 결과, {reference} 대비 예상비용 {pct:.1f}% 절감"
    if c.cost_diff > 0:
        return f"예상비용 증가 {pct:.1f}%"
    return "예상비용 변화 없음"


def demand_text(c: Comparison) -> str:
    if not c.demand_changes:
        return ""
    return "수요 조건이 다름: " + ", ".join(f"{sid} {a} → {b}" for sid, a, b in c.demand_changes)


def conditions_text(ref: PlanSnapshot, target: PlanSnapshot, c: Comparison) -> str:
    def same(flag: bool) -> str:
        return "같음" if flag else "다름"
    checked = "양쪽 검증 통과" if ref.status == target.status == "VALIDATED" else "검증 미통과 안 포함"
    return (f"비교 조건: 업체별 수요 {same(c.same_demand)} · 운영 제약 {same(ref.versions[1] == target.versions[1])}"
            f" · 비용 기준 {same(ref.versions[2] == target.versions[2])} · {checked}")


def comparison_table(baseline: PlanSnapshot, ref: PlanSnapshot, target: PlanSnapshot) -> pd.DataFrame:
    """두 안의 숫자 표(기준, 대상, 차이 = 대상 − 기준). 칸은 모두 글자(숫자·글자가 섞인 열은 화면에서 오류 로그를 남긴다)."""
    c = compare_snapshots(ref, target)
    moved = moved_count(baseline, ref), moved_count(baseline, target)
    rows = [[f"{kpis['vehicles_used']}", f"{kpis['total_distance']:.2f}", f"{kpis['total_cost']:.2f}",
             f"{kpis['overall_utilization_pct']:.1f}%", f"{n}"] for kpis, n in ((c.before, moved[0]), (c.after, moved[1]))]
    rows.append([f"{c.diff('vehicles_used'):+d}", f"{c.diff('total_distance'):+.2f}",
                 f"{c.cost_diff:+.2f} ({c.cost_pct:+.1f}%)", f"{c.diff('overall_utilization_pct'):+.1f}%p",
                 f"{moved[1] - moved[0]:+d}"])
    table = pd.DataFrame(list(zip(*rows)), index=COMPARISON_ROWS, columns=[ref.plan_id, target.plan_id, "차이"])
    table.index.name = "항목"
    return table


def plan_list(baseline: PlanSnapshot, plans: Sequence[PlanSnapshot]) -> pd.DataFrame:
    """저장 목록: 첫 행 Baseline, 다음은 저장안(저장 순). 바뀐 업체·수요 조건은 Baseline 대비."""
    def row(p: PlanSnapshot, demand: str, check: str, saved_at: str) -> list[str]:
        k = p.plan_kpis
        return [plan_label(p), change_summary(baseline, p), f"{k['vehicles_used']}", f"{k['total_distance']:.2f}",
                f"{k['total_cost']:.2f}", f"{k['overall_utilization_pct']:.1f}%", f"{moved_count(baseline, p)}",
                demand, check, saved_at]
    rows = [row(baseline, "기준", "통과", "—")]
    rows += [row(p, "다름" if demand_differences(baseline, p) else "같음", f"통과 · 입력 버전 {p.input_revision}",
                 p.saved_at or "—") for p in plans]
    return pd.DataFrame(rows, columns=["시나리오", "변경 요약", "운행 차량", "총 거리", "예상 총비용", "전체 적재율",
                                       "바뀐 업체", "수요 조건", "검증", "저장 시각"])


def reference_name(ref: PlanSnapshot) -> str:
    """성과 문구의 "… 대비": 기준이 Baseline이면 기존 운영, 저장안이면 그 ID."""
    return "기존 운영" if ref.plan_id == BASELINE_ID else ref.plan_id


def _side(p: PlanSnapshot) -> str:
    return p.plan_id if p.plan_id == BASELINE_ID else f"{p.plan_id} 입력 버전 {p.input_revision}"


def comparison_csv(baseline: PlanSnapshot, ref: PlanSnapshot, target: PlanSnapshot) -> bytes:
    """비교 표 → 빈 줄 → 비교 대상·조건·수요·성과 문구·예상값 표시. 엑셀에서 한글이 깨지지 않게 BOM을 붙인다."""
    c = compare_snapshots(ref, target)
    out = io.StringIO()
    comparison_table(baseline, ref, target).to_csv(out, lineterminator="\n")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([])
    writer.writerow(["비교 대상", f"{_side(ref)} / {_side(target)}"])
    lines = [conditions_text(ref, target, c), demand_text(c), outcome_text(c, reference_name(ref)), EXPORT_NOTE]
    writer.writerows([line] for line in lines if line)
    return out.getvalue().encode("utf-8-sig")


def comparison_json(baseline: PlanSnapshot, ref: PlanSnapshot, target: PlanSnapshot) -> str:
    """두 안의 저장 묶음 전체와 비교 조건·성과 문구."""
    c = compare_snapshots(ref, target)
    comparison = {"reference": ref.plan_id, "target": target.plan_id, "conditions": conditions_text(ref, target, c),
                  "demand": demand_text(c), "outcome": outcome_text(c, reference_name(ref)),
                  "table": comparison_table(baseline, ref, target).reset_index().to_dict("records")}
    return json.dumps({"note": EXPORT_NOTE, "comparison": comparison, "plans": [asdict(ref), asdict(target)]},
                      ensure_ascii=False, indent=2)
