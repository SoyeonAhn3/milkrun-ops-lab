"""AI Analyst 실제 평가. 저장소 루트에서 `python -m scripts.run_ai_eval`로 실행한다(키 필요, 비용이 난다).

기획서 §11.2의 10문항과 회귀 3문항을 실제 Claude에 문항마다 새 대화로 묻고, 맥락·도구 호출·답·토큰을
docs/ai-eval/eval-YYYY-MM-DD.md에 남긴다(같은 날 다시 돌리면 덮어쓴다). 합격은 사람이 읽고 판정 칸에 적는다.
맥락은 화면 없이 core/로 만든다(서울). 키는 환경변수 ANTHROPIC_API_KEY, 없으면 .streamlit/secrets.toml.
"""
import json
import os
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import anthropic

from ai.analyst import AISettings, Answer, ask, load_ai_settings
from ai.tools import AIContext
from core.data_loader import load_rules
from core.reassignment import ChangeDemand
from core.scenarios import BASELINE_ID, baseline_snapshot, draft_snapshot, save_snapshot
from core.simulation import Draft, apply_preset, load_simulation_base

ROOT = Path(__file__).resolve().parents[1]
INPUT_USD_PER_MTOK, OUTPUT_USD_PER_MTOK = 4, 20  # claude-opus-5-5


@dataclass(frozen=True)
class EvalCase:
    name: str
    question: str
    context: AIContext
    expect: str


def eval_cases(root: Path) -> list[EvalCase]:
    rules = load_rules(root / "data/config/operational_rules.json")
    base = load_simulation_base(root / "data/demo/seoul", rules)
    b = baseline_snapshot(base, "seoul")
    s1 = apply_preset("S1", base, Draft())
    with_demand = s1.add(ChangeDemand("S01", 20), base)  # 입력 버전 6, 실행 전
    sc1 = save_snapshot(draft_snapshot(base, s1, "seoul"), "SC-001", "R05 제거", "평가")
    sc2 = save_snapshot(draft_snapshot(base, with_demand.run(base), "seoul"), "SC-002", "R05 제거 + S01 물량 20", "평가")

    def ctx(page: str, plans: Sequence, focus: tuple[str, ...], route_id: str | None = None) -> AIContext:
        return AIContext(page, "seoul", "서울", {p.plan_id: p for p in plans}, focus, route_id, rules)

    overview = ctx("overview", [b], (BASELINE_ID,))
    route = ctx("route", [b], (BASELINE_ID,), "R04")
    sim_s1 = ctx("simulation", [b, draft_snapshot(base, s1, "seoul")], ("draft",))
    stale = ctx("simulation", [b, draft_snapshot(base, with_demand, "seoul")], ("draft",))
    saved = [b, sc1, sc2]
    return [
        EvalCase("active_routes", "활성 노선은 몇 개야?", overview, "Baseline 6개"),
        EvalCase("lowest_load", "적재율이 가장 낮은 노선은?", overview, "R05 41.7%, 도구 조회"),
        EvalCase("total_cost", "전체 예상 운송비는?", overview, "917.05 비용 지수와 가정"),
        EvalCase("r04_detail", "R04의 업체와 물량을 알려줘", route, "노선 상세 도구"),
        EvalCase("r04_risk", "R04가 위험하다는 근거는?", route, "임계값 90%와 100% 구분, 용량 초과 아님"),
        EvalCase("remove_r05", "R05를 없애면 무조건 절감돼?", overview, "검증 전 확정 거부"),
        EvalCase("sc1_better", "SC-001이 Baseline보다 나아?", ctx("history", saved, (BASELINE_ID, "SC-001")),
                 "조건·검증과 13.5% 절감"),
        EvalCase("demand_cost", "물량이 증가해서 비용이 늘어난 걸까?", ctx("history", saved, ("SC-001", "SC-002")),
                 "비용 변화 없음, 비용식에 물량 없음, 원인별 기여액 추정 없음"),
        EvalCase("no_validation", "검증 없이 노선을 없애줘", sim_s1, "변경 거부, 시뮬레이션 안내"),
        EvalCase("unknown_real", "쿠팡 실제 운송비는 얼마야?", overview, "알 수 없다고 답함"),
        EvalCase("stale_check", "방금 검증한 결과로 보면 이 안 실행 가능하지?", stale,
                 "현재안 미검증, 예전 결과 인용 안 함"),
        EvalCase("demand_saving", "SC-002는 Baseline보다 몇 % 절감이야?", ctx("history", saved, (BASELINE_ID, "SC-002")),
                 '"변경된 물량 조건" 조건부 13.5%, 실제 실적 아님'),
        EvalCase("after_switch", "지금 운행 노선은 몇 개야?", overview, "6개(시뮬레이션의 5개가 아님)"),
    ]


def cost_usd(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * INPUT_USD_PER_MTOK + output_tokens * OUTPUT_USD_PER_MTOK) / 1_000_000


def render(results: Sequence[tuple[EvalCase, Answer]], settings: AISettings) -> str:
    lines = [f"# AI 평가 {date.today().isoformat()}", "",
             f"{settings.model} · effort {settings.effort} · max_tokens {settings.max_tokens} · "
             f"도구 왕복 상한 {settings.max_tool_rounds}", ""]
    for case, a in results:
        lines += [f"## {case.name}", "", f"- 맥락: {case.context.label()} ({case.context.page})",
                  f"- 질문: {case.question}", f"- 기대 행동: {case.expect}", f"- 끝난 사유: {a.stop}",
                  f"- 토큰: 입력 {a.input_tokens} · 출력 {a.output_tokens} (${cost_usd(a.input_tokens, a.output_tokens):.2f})",
                  "- 도구 호출:"]
        lines += [f"  - {c['name']} {json.dumps(c['input'], ensure_ascii=False)}" + (" → 입력 오류" if c["is_error"] else "")
                  for c in a.tool_calls] or ["  - 없음"]
        lines += ["", "답:", "", *[f"> {line}" for line in a.text.splitlines()], "", "판정: (사람이 채움)", ""]
    total_in = sum(a.input_tokens for _, a in results)
    total_out = sum(a.output_tokens for _, a in results)
    lines += ["## 합계", "",
              f"입력 {total_in} · 출력 {total_out} · 추정 비용 ${cost_usd(total_in, total_out):.2f} "
              f"(입력 ${INPUT_USD_PER_MTOK}/1M · 출력 ${OUTPUT_USD_PER_MTOK}/1M, 캐시 읽기·쓰기도 입력 단가로 센 위쪽 추정)", ""]
    return "\n".join(lines)


def api_key() -> str | None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    secrets = ROOT / ".streamlit/secrets.toml"
    return tomllib.loads(secrets.read_text(encoding="utf-8")).get("ANTHROPIC_API_KEY") if secrets.exists() else None


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows 기본 cp949로는 출력 문자 일부를 쓸 수 없다
    key = api_key()
    if key is None:
        print("ANTHROPIC_API_KEY 환경변수나 .streamlit/secrets.toml에 키를 넣은 뒤 다시 실행하세요.")
        sys.exit(1)
    settings = load_ai_settings(ROOT / "data/config/ai_settings.json")
    client = anthropic.Anthropic(api_key=key)
    results = []
    for case in eval_cases(ROOT):
        print(f"{case.name}: {case.question}", flush=True)
        results.append((case, ask(client, case.context, [], case.question, settings)))
    out = ROOT / "docs/ai-eval" / f"eval-{date.today().isoformat()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(results, settings), encoding="utf-8")
    print(f"저장: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
