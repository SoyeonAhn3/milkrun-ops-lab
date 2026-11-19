"""AI Analyst의 맥락·허용 목록과 읽기 전용 도구 3개, 키가 없을 때의 계산 결과 요약.

숫자는 화면과 같은 계산 결과(PlanSnapshot의 KPI 행, core.scenarios의 비교·문구)를 반올림만 해서 돌려준다.
도구는 화면이 넘긴 맥락(AIContext)의 계획만 읽고 아무것도 바꾸지 않는다. 잘못된 입력은 고치지 않고 거부한다.
"""
import json
from dataclasses import dataclass
from typing import Callable

import pandas as pd

from core.data_loader import OperationRules
from core.scenarios import (BASELINE_ID, EXPORT_NOTE, ROUTE_STATUS_TEXT, STATUS_TEXT, PlanSnapshot, change_summary,
                            compare_snapshots, comparison_table, conditions_text, demand_differences, demand_text,
                            moved_count, outcome_text, plan_label, reference_name)
from core.simulation import route_risks
from core.virtual_clock import to_clock, to_duration

PREVIEW_NOTE = "적재 미리보기 · 시간·경로 미검증"


@dataclass(frozen=True)
class AIContext:
    """화면이 만들어 넘기는 AI의 기준. plans는 이 화면에서 볼 수 있는 계획(항상 Baseline 포함), focus는 기본 대상."""
    page: str  # overview | route | simulation | history
    sido_key: str
    sido_name: str
    plans: dict[str, PlanSnapshot]
    focus: tuple[str, ...]
    route_id: str | None
    rules: OperationRules

    def key(self) -> tuple:
        """대화를 이어 갈 기준. 바뀌면 화면이 대화를 비운다(실행은 입력 버전을 바꾸지 않으므로 대화가 이어진다)."""
        return (self.page, self.sido_key, self.route_id) + tuple((pid, self.plans[pid].input_revision)
                                                                 for pid in self.focus)

    def label(self) -> str:
        if self.page == "simulation":
            d = self.plans[self.focus[0]]
            return f"{self.sido_name} 편집 중인 안 · 입력 버전 {d.input_revision} · {STATUS_TEXT[d.status]}"
        if self.page == "history" and len(self.focus) == 2:
            ref, target = (self.plans[pid] for pid in self.focus)
            return f"{_side(target)} vs {_side(ref)}"
        return f"현재 운영 · Baseline · {self.sido_name}" + (f" · {self.route_id}" if self.page == "route" else "")


def _side(p: PlanSnapshot) -> str:
    return p.plan_id if p.plan_id == BASELINE_ID else f"{p.plan_id} · 입력 버전 {p.input_revision}"


def _schema(**properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


PLAN_ID = {"type": "string", "description": "계획 ID. Baseline(현재 운영), draft(편집 중인 안), SC-001 같은 저장안"}
REVISION = {"type": "integer", "description": "그 계획의 입력 버전. Baseline은 0"}
TOOLS = [
    {"name": "get_operation_summary",
     "description": "계획 하나의 데이터 기준·검증 상태·전체 KPI·노선별 요약·위험 노선·Baseline 대비 변경을 돌려준다. "
                    "경로 KPI가 없는 계획(미실행·해 미발견·불가능 입증)은 거리·비용·시각 없이 상태와 적재 미리보기만 준다.",
     "input_schema": _schema(plan_id=PLAN_ID, input_revision=REVISION), "strict": True},
    {"name": "get_route_details",
     "description": "계획의 노선 하나: 방문 순서, 업체별 물량·도착·상차 시작·대기·상차 시작 여유·누적 적재, "
                    "거리·비용·FC 복귀·마감 여유. 시각은 가상 시각 글자다.",
     "input_schema": _schema(plan_id=PLAN_ID, input_revision=REVISION,
                             route_id={"type": "string", "description": "노선 ID(예: R04)"}),
     "strict": True},
    {"name": "compare_scenarios",
     "description": "두 계획의 비교 표(차이 = plan_b − plan_a), 비교 조건(업체별 수요·운영 제약·비용 기준·검증), "
                    "바뀐 물량, 성과 문구를 돌려준다. 성과 문구는 양쪽이 검증을 통과했을 때만 있다.",
     "input_schema": _schema(plan_a=PLAN_ID, revision_a=REVISION, plan_b=PLAN_ID, revision_b=REVISION),
     "strict": True},
]
_TYPES = {"string": str, "integer": int}


class ToolInputError(ValueError):
    """맥락 밖의 계획·노선, 맞지 않는 입력 버전, 스키마와 다른 입력. AI에 is_error 도구 결과로 돌려준다."""


def _check_input(name: str, tool_input: dict) -> None:
    tool = next((t for t in TOOLS if t["name"] == name), None)
    if tool is None:
        raise ToolInputError(f"없는 도구: {name}")
    properties = tool["input_schema"]["properties"]
    if set(tool_input) != set(properties):
        raise ToolInputError(f"입력 항목은 {', '.join(properties)}여야 합니다. 받은 항목: {', '.join(tool_input)}")
    for key, value in tool_input.items():
        expected = _TYPES[properties[key]["type"]]
        if not isinstance(value, expected) or isinstance(value, bool):
            raise ToolInputError(f"{key} 형식이 맞지 않습니다: {value!r}")


def _plan(context: AIContext, plan_id: str, input_revision: int) -> PlanSnapshot:
    if plan_id not in context.plans:
        raise ToolInputError(f"이 화면에서 볼 수 없는 계획: {plan_id}. 볼 수 있는 계획: {', '.join(context.plans)}")
    current = context.plans[plan_id].input_revision
    if input_revision != current:
        raise ToolInputError(f"입력 버전이 맞지 않습니다: {plan_id} 요청 {input_revision} · 지금 {current}. "
                             "현재안은 미검증이거나 다시 실행해야 할 수 있으니 지금 입력 버전으로 다시 조회하세요.")
    return context.plans[plan_id]


def _basis(p: PlanSnapshot) -> str:
    version = "" if p.plan_id == BASELINE_ID else f" · 입력 버전 {p.input_revision}"
    return f"{plan_label(p)}{version} · {STATUS_TEXT[p.status]}"


def _preview(p: PlanSnapshot, route: dict, capacity: int) -> dict:
    load = sum(p.demands[sid] for sid in route["supplier_ids"])
    return {"load_preview": load, "utilization_preview_pct": round(load * 100 / capacity, 1), "note": PREVIEW_NOTE}


def _capacity(context: AIContext) -> int:
    return context.plans[BASELINE_ID].route_rows[0]["capacity"]


def operation_summary(context: AIContext, plan_id: str, input_revision: int) -> dict:
    p = _plan(context, plan_id, input_revision)
    baseline = context.plans[BASELINE_ID]
    out = {"basis": _basis(p), "note": EXPORT_NOTE, "status": p.status, "status_text": STATUS_TEXT[p.status],
           "issues": list(p.issues)}
    if p.plan_id != BASELINE_ID:
        out["changes"] = {"summary": change_summary(baseline, p), "moved_suppliers": moved_count(baseline, p),
                          "demand_changes": [f"{sid} {a} → {b}" for sid, a, b in demand_differences(baseline, p)]}
    if p.plan_kpis is None:
        out["plan_kpis"] = None
        out["routes"] = [{"route_id": r["route_id"], "active": r["active"], "supplier_ids": r["supplier_ids"],
                          **(_preview(p, r, _capacity(context)) if r["active"] else {})} for r in p.routes]
        return out
    k = p.plan_kpis
    out["plan_kpis"] = {
        "vehicles_used": k["vehicles_used"], "active_routes": k["active_routes"], "supplier_count": k["supplier_count"],
        "missing_suppliers": k["missing_suppliers"], "duplicate_suppliers": k["duplicate_suppliers"],
        "total_load": k["total_load"], "total_capacity": k["total_capacity"],
        "overall_utilization_pct": round(k["overall_utilization_pct"], 1),
        "total_distance": round(k["total_distance"], 2), "fixed_cost_total": k["fixed_cost_total"],
        "distance_cost_total": round(k["distance_cost_total"], 2), "total_cost": round(k["total_cost"], 2)}
    out["routes"] = [{"route_id": r["route_id"], "vehicle_id": r["vehicle_id"], "supplier_count": r["supplier_count"],
                      "total_load": r["total_load"], "capacity": r["capacity"],
                      "utilization_pct": round(r["utilization_pct"], 1),
                      "load_band": ROUTE_STATUS_TEXT[r["load_band"]], "distance": round(r["distance"], 2),
                      "route_cost": round(r["route_cost"], 2), "return_clock": to_clock(r["return_time"], context.rules),
                      "fc_slack": to_duration(r["fc_slack"], context.rules), "deadline_alert": r["deadline_alert"]}
                     for r in p.route_rows]
    out["risks"] = [f"{rid} {ROUTE_STATUS_TEXT[risk]}" for rid, risk in sorted(route_risks(pd.DataFrame(p.route_rows)))]
    return out


def route_details(context: AIContext, plan_id: str, input_revision: int, route_id: str) -> dict:
    p = _plan(context, plan_id, input_revision)
    route = next((r for r in p.routes if r["route_id"] == route_id), None)
    if route is None:
        raise ToolInputError(f"없는 노선: {route_id}. 이 시도의 노선: {', '.join(r['route_id'] for r in p.routes)}")
    out = {"basis": _basis(p), "note": EXPORT_NOTE, "status": p.status, "status_text": STATUS_TEXT[p.status],
           "route_id": route_id, "active": route["active"]}
    if not route["active"]:
        return {**out, "stops": [], "message": "운행 제외 노선"}
    if p.plan_kpis is None:
        return {**out, **_preview(p, route, _capacity(context)), "issues": list(p.issues),
                "stops": [{"supplier_id": sid, "demand": p.demands[sid]} for sid in route["supplier_ids"]]}
    rules = context.rules
    r = next(row for row in p.route_rows if row["route_id"] == route_id)
    stops = sorted((s for s in p.stop_rows if s["route_id"] == route_id), key=lambda s: s["seq"])
    return {**out, "vehicle_id": r["vehicle_id"], "total_load": r["total_load"], "capacity": r["capacity"],
            "utilization_pct": round(r["utilization_pct"], 1), "load_band": ROUTE_STATUS_TEXT[r["load_band"]],
            "distance": round(r["distance"], 2), "route_cost": round(r["route_cost"], 2),
            "return_clock": to_clock(r["return_time"], rules), "fc_deadline_clock": to_clock(rules.fc_deadline, rules),
            "fc_slack": to_duration(r["fc_slack"], rules), "duration": to_duration(r["duration"], rules),
            "wait_total": to_duration(r["wait_total"], rules),
            "stops": [{"supplier_id": s["supplier_id"], "demand": s["demand"],
                       "pickup_window": f"{to_clock(s['pickup_ready'], rules)}–{to_clock(s['pickup_due'], rules)}",
                       "arrival_clock": to_clock(s["arrival"], rules),
                       "pickup_start_clock": to_clock(s["service_start"], rules),
                       "wait": to_duration(s["wait"], rules),
                       "pickup_start_slack": to_duration(s["pickup_start_slack"], rules),
                       "load_after_pickup": s["load_after_pickup"]} for s in stops]}


def scenario_comparison(context: AIContext, plan_a: str, revision_a: int, plan_b: str, revision_b: int) -> dict:
    a, b = _plan(context, plan_a, revision_a), _plan(context, plan_b, revision_b)
    if a.plan_kpis is None or b.plan_kpis is None:
        raise ToolInputError("경로 KPI가 없는 계획은 비교할 수 없습니다")
    c = compare_snapshots(a, b)
    validated = a.status == b.status == "VALIDATED"
    return {"basis": [_basis(a), _basis(b)], "note": EXPORT_NOTE,
            "table": comparison_table(context.plans[BASELINE_ID], a, b).reset_index().to_dict("records"),
            "conditions": conditions_text(a, b, c), "demand": demand_text(c),
            "outcome": outcome_text(c, reference_name(a)) if validated
            else "검증을 통과하지 못한 안이 있어 성과 문구가 없습니다. 위 값은 미리보기입니다."}


HANDLERS: dict[str, Callable[..., dict]] = {"get_operation_summary": operation_summary,
                                            "get_route_details": route_details,
                                            "compare_scenarios": scenario_comparison}


def run_tool(context: AIContext, name: str, tool_input: dict) -> tuple[str, bool]:
    """(JSON 글, is_error). 입력 오류만 도구 결과로 돌려주고, 그 밖의 예외(코드 버그)는 그대로 올린다."""
    try:
        _check_input(name, tool_input)
        result = HANDLERS[name](context, **tool_input)
    except ToolInputError as e:
        return f"입력 오류: {e}", True
    return json.dumps(result, ensure_ascii=False), False


def _summary_lines(s: dict) -> list[str]:
    lines = [f"**{s['basis']}**"]
    k = s["plan_kpis"]
    if k is None:
        lines.append("경로 KPI 없음: " + " / ".join(s["issues"]))
        lines += [f"- {r['route_id']}: " + ("운행 제외" if not r["active"] else
                  f"{', '.join(r['supplier_ids'])} · 적재 {r['load_preview']} ({r['utilization_preview_pct']:.1f}%) · {r['note']}")
                  for r in s["routes"]]
    else:
        lines.append(f"운행 차량 {k['vehicles_used']} · 총 거리 {k['total_distance']:.2f} · "
                     f"예상 총비용 {k['total_cost']:.2f} · 전체 적재율 {k['overall_utilization_pct']:.1f}%")
        lines.append("위험 노선: " + (", ".join(s["risks"]) or "없음"))
        if s["issues"]:
            lines.append("검증 실패: " + "; ".join(s["issues"]))
    if "changes" in s:
        lines.append(f"Baseline 대비 변경: {s['changes']['summary']}")
    return lines


def _route_lines(d: dict) -> list[str]:
    head = f"**{d['route_id']}** 방문 " + " → ".join(stop["supplier_id"] for stop in d["stops"])
    if "return_clock" not in d:
        return [head]
    return [head, f"적재율 {d['utilization_pct']:.1f}% ({d['total_load']}/{d['capacity']}, {d['load_band']}) · "
                  f"거리 {d['distance']:.2f} · 비용 {d['route_cost']:.2f} · FC 복귀 {d['return_clock']} · "
                  f"마감 {d['fc_deadline_clock']} · 마감 여유 {d['fc_slack']}"]


def fallback_summary(context: AIContext) -> str:
    """AI 없이 보이는 계산 결과 요약(마크다운). 도구와 같은 함수로 만든다."""
    if context.page == "history" and len(context.focus) == 2:
        (ref_id, target_id), plans = context.focus, context.plans
        out = scenario_comparison(context, ref_id, plans[ref_id].input_revision, target_id,
                                  plans[target_id].input_revision)
        lines = [f"**{' vs '.join(reversed(out['basis']))}**"]
        lines += [f"- {row['항목']}: {row[ref_id]} → {row[target_id]} ({row['차이']})" for row in out["table"]]
        lines += [line for line in (out["conditions"], out["demand"], out["outcome"]) if line]
    else:
        pid = context.focus[0]
        rev = context.plans[pid].input_revision
        lines = _summary_lines(operation_summary(context, pid, rev))
        if context.page == "route":
            lines += _route_lines(route_details(context, pid, rev, context.route_id))
    return "  \n".join(lines + [EXPORT_NOTE])
