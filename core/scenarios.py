"""저장안: Baseline·편집 중인 안·저장한 안을 같은 모양의 바뀌지 않는 묶음(PlanSnapshot)으로 다룬다.

저장안은 화면 세션에 오래 남는다. 앱이 켜진 채 코드가 바뀌면 Streamlit은 모듈만 다시 읽으므로, 묶음에는
우리 클래스의 인스턴스(조작 등)를 두지 않고 JSON으로 옮길 수 있는 값만 둔다. 조작은 JSON 사전으로 두고
다시 편집할 때 지금 코드의 조작으로 되살린다. 표는 레코드 목록이라 저장 뒤 계산 코드가 바뀌어도 숫자가 그대로다.
"""
from dataclasses import dataclass, replace
from typing import Sequence

import pandas as pd

from core.constraint_validator import RoutePlan
from core.reassignment import assign, operation_from_json, operation_to_json
from core.simulation import Draft, SimulationBase, start_from

BASELINE_ID = "Baseline"
DRAFT_ID = "draft"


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
