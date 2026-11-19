🌐 [한국어](./README_ko.md) | [English](./README.md)

# MilkRun Ops Lab
> 공개 VRPTW 벤치마크로 밀크런 업체 재배정·노선 통합을 필수 제약으로 검증하고 예상 비용을 비교하는 운영 시뮬레이터.

## 개요

밀크런 운영 담당자는 업체를 다른 노선으로 옮기거나 덜 찬 노선을 없앨 때 용량·픽업 시간창·FC 복귀 마감을 지키는지, 비용이 어떻게 바뀌는지 알아야 한다. 이 프로젝트는 Solomon C101 벤치마크로 시도 3곳(서울·경기·경남)마다 FC 1곳과 고정된 6노선 기준 운영(Baseline), 검증된 6 → 5 통합 사례를 만들고, 솔버 결과를 그대로 믿지 않고 독립 검증기로 모든 계획을 다시 확인한다.

포트폴리오·데모 프로젝트다. 데이터는 데모 조건을 명시한 공개 벤치마크이며 실제 배차 데이터가 아니고, 비용은 모두 비용 지수로 계산한 예상값이다.

현재 상태: Phase 3(비교 및 AI)까지 끝났다. 세 화면 모두 제목 옆에서 시도를 고른다. 기준 운영을 보는 Streamlit 화면 2개(운영 현황, 노선 상세)가 있고, 화면 숫자는 DuckDB SQL로 계산해 Python 계산·고정 파일과 테스트로 교차 검증한다. 세 번째 화면(시뮬레이션)에서 업체 이동·노선 운행 제외·물량 변경을 한 뒤, 손댄 노선을 다시 계산하고 전체 계획을 검증해 기존 운영과 비교한다. 시뮬레이션 작업은 시도마다 따로 남는다. 검증을 통과한 시뮬레이션은 브라우저 세션 안에 저장할 수 있고, 네 번째 화면(시나리오 기록)에서 두 안을 비교하고, 저장안을 다시 편집하고, 비교를 CSV·JSON으로 내려받는다. 모든 화면에 AI Analyst 칸이 있어 같은 계산을 읽는 읽기 전용 도구 3개로 답한다. API 키가 없으면 계산 결과 요약만 보인다.

## 목차
- [동작 흐름](#동작-흐름)
- [데이터와 데모 조건](#데이터와-데모-조건)
- [기술 스택](#기술-스택)
- [빠른 시작](#빠른-시작)
- [테스트](#테스트)
- [프로젝트 구조](#프로젝트-구조)
- [문서](#문서)
- [현재 상태](#현재-상태)
- [한계점](#한계점)

## 동작 흐름

```text
data/raw/c101.txt (고객 100곳 → 업체 S01~S100)
  ↓ data/config/sido.json의 고객 번호로 시도 3곳에 나눔(서울 25·경기 27·경남 28, 합계 80곳)
  ↓ 시도마다: FC 기준 각도로 업체 정렬
  ↓ 이어진 업체 3곳 이상 묶음마다 OR-Tools로 방문 순서 계산(차량 1대, 시간창)
  ↓ 노선마다 독립된 시간·적재 재구성으로 다시 검증(제약 V01~V09)
  ↓ 한 줄을 부채꼴 6조각으로 자르는 모든 경우 시험 → 저적재·정상·Capa 위험 노선이 섞인 계획만 남김
  ↓ 각 계획에서 저적재 노선 하나를 없애고 업체를 재배정 → 검증된 최대 절감 사례 선택
  ↓ 세 시도가 모두 통과한 용량 선택 → data/demo/<시도>/에 저장(baseline_routes.json, known_improvement.json, suppliers.csv, vehicles.csv)
  ↓ 고정 파일을 DuckDB 메모리 테이블로 올려 노선별·방문별·전체 KPI를 SQL로 계산
  ↓ Streamlit 화면(고른 시도만): 운영 현황(KPI·먼저 볼 노선·노선별 표), 노선 상세(경로도·제약 검토·타임라인·업체 목록), 시뮬레이션(조작 → 손댄 노선 재계산 → 전체 검증 → 기존/예상 비교), 시각은 가상 시각(06:00~16:18)
  ↓ 검증 통과한 Draft를 고정 복사본으로 저장(세션 안) → 시나리오 기록: 두 안 비교, 다시 편집, CSV·JSON
  ↓ AI Analyst 칸: Claude가 그 화면이 허용한 계획에 읽기 전용 도구를 불러 답함(숫자는 도구 결과만)
```

## 데이터와 데모 조건

| 항목 | 값 |
|------|-----|
| 출처 | Solomon VRPTW C101 고객 100곳 중 80곳(시도 3곳) — `https://raw.githubusercontent.com/CervEdin/solomon-vrptw-benchmarks/main/c/1/c101.txt` |
| SHA-256 | `bb9cc415285b1f18ed5ba1428c1caa9e31e880c72c7561587b061266229cf077` (테스트가 확인) |
| 차량 용량 | **120** (데모 조건, 원본은 200). 110~150을 비교해 모두 통과했고 120을 유지 |
| 시도 | 서울(S01~S25, R01~R06) · 경기(S26~S52, R07~R12) · 경남(S70·S71·S73·S76~S100, R13~R18). 시도마다 FC 1곳·차량 6대, 시도 사이 업체 이동 없음 |
| 노선당 업체 수 | 최소 3곳 |
| 거리·시간 | 유클리드 거리, 이동시간 = 거리(벤치마크 단위, 시각 변환 없음) |
| 비용(`cost-v1`) | 운행 차량 1대당 고정비 100 + 거리 1단위당 1 (통화가 아닌 비용 지수) |
| 적재율 구간 | 저적재 < 50%, Capa 위험 ≥ 90% |
| 주소 | 노선마다 그 시도의 실제 시군구 이름을 **가상 배치 주소**로 붙인다(FC는 서울 영등포구·경기 의정부시·경남 진주시로 가정, 세 시도가 원본 FC 좌표 하나를 같이 쓴다). 실제 위치가 아니다 |

용량 120의 고정 결과(시도마다 6노선, 개선 사례는 저적재 노선의 업체 3곳을 이웃 노선으로 옮기고 그 노선을 운행 제외해 모든 제약을 통과):

| 시도 | Baseline 예상 총비용 | 개선 사례 | 예상 절감 |
|------|------|------|------|
| 서울 | 917.05 | R05 운행 제외, S21·S22·S23 → R06 | 123.89 (−13.5%) |
| 경기 | 960.67 | R11 운행 제외, S43·S44·S45 → R10 | 140.95 (−14.7%) |
| 경남 | 1139.06 | R13 운행 제외, S77·S79·S80 → R15 | 149.76 (−13.1%) |

## 기술 스택

| Technology | Role | Why |
|------------|------|-----|
| Python 3.12 | 모든 계산 코드와 스크립트 | `requirements.txt`의 버전을 3.12 기준으로 고정 |
| Google OR-Tools | 시간창을 지키는 노선 하나의 방문 순서 계산 | 시간창 경로 문제를 다루고, 결과는 자체 코드로 다시 검증 |
| pytest | 손계산 예제, 고정 파일 검사, 재생성 검사 | 위험 영역 계산(적재·시간·비용)을 테스트로 묶어 둠 |
| DuckDB · pandas | 고정 파일을 메모리 테이블로 올려 화면 KPI를 SQL로 계산 | 같은 SQL을 시뮬레이션 계획에도 쓰고, Python 계산과 교차 검증 |
| Streamlit | 운영 현황·노선 상세·시뮬레이션 화면, 화면 테스트(`AppTest`) | 계산은 `core/`에 두고 화면은 그리기만 함 |
| Plotly | 경로도(좌표 평면)와 방문 순서 타임라인 | 확대·이동과 마우스 올림 정보 |
| Anthropic Claude API(`anthropic`, 모델 `claude-opus-5-5`) | AI Analyst 칸과 실제 AI 평가 | 엄격한 스키마의 도구 사용. 질문 반복을 직접 짜서 가짜 클라이언트로 테스트 |

## 빠른 시작

사전 요구사항: Python 3.12. 가상환경은 OneDrive 밖에 둔다.

```bat
python -m venv %USERPROFILE%\.venvs\milkrun-ops-lab
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m pip install -r requirements.txt
```

원본에서 데모 데이터를 다시 만든다(저장소 루트에서 실행):

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m scripts.build_demo_data
```

시도마다 용량 비교표를 출력하고 세 시도가 모두 통과한 용량을 고른 뒤, 시도별 S2·S3 시나리오 결과와 노선별 주소를 출력하고 `data/demo/<시도>/`를 다시 쓴다. 한 시도라도 S2·S3 대상을 찾지 못하면 아무 파일도 쓰지 않고 멈춘다. 다시 실행해도 같은 파일이 나온다.

화면을 띄운다(저장소 루트에서 실행). 첫 화면은 운영 현황이다:

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m streamlit run app.py
```

선택: AI Analyst 칸을 쓰려면 Anthropic API 키를 `.streamlit/secrets.toml`(Git 제외)이나 환경변수 `ANTHROPIC_API_KEY`에 넣는다. 키가 없으면 칸에는 계산 결과 요약만 보인다. 질문은 브라우저 세션마다 5개, 앱 전체 하루 10개까지다(`data/config/ai_settings.json`).

```toml
ANTHROPIC_API_KEY = "sk-ant-..."
```

실제 AI 평가를 돌린다(키가 필요하고 비용이 난다. 2026-11-19에 13문항 약 $0.54). 문항마다 새 대화로 묻고 `docs/ai-eval/eval-YYYY-MM-DD.md`에 쓴다(같은 날 다시 돌리면 덮어씀). 판정은 사람이 채운다:

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m scripts.run_ai_eval
```

## 테스트

```bat
%USERPROFILE%\.venvs\milkrun-ops-lab\Scripts\python.exe -m pytest
```

테스트 257개(고정 파일 검사는 시도마다 돈다. 실제 API를 부르는 테스트는 없다): 원본 해시, 시도 정의(고객 번호 겹침 없음), 손계산 제약 예제(V01~V09·V11), 적재율 구간 경계, 솔버 정수화 안전성, 조작 재생, 용량 120 탐색과 사전 정확 탐색의 일치, 고정 파일과 재계산·재생성 결과의 일치, DuckDB SQL KPI = Python 계산 = 고정 파일, 가상 시각 반올림, 차트 값, 시뮬레이션(S1 재현·S2 해 미발견·S3 불가능 입증·Undo·revision과 저장 잠김), 저장안과 비교(뒤 편집에 바뀌지 않는 스냅숏, 수요 조건, CSV·JSON), AI 도구(허용 목록, 예전 입력 버전 거부, 도구 숫자 = 화면 숫자), 가짜 클라이언트로 AI 질문 반복(도구 상한, 종료 사유, API 오류), 화면(`AppTest`) 문구·시도와 노선 선택·시도마다 따로 남는 Draft·저장·시나리오 기록·다시 편집·AI 칸.

## 프로젝트 구조

```text
milkrun-ops-lab/
├── app.py                     # Streamlit 진입점(메뉴)
├── pages/                     # 화면: overview.py(운영 현황), route_management.py(노선 상세), simulation.py(시뮬레이션), scenario_history.py(시나리오 기록)
├── ui/                        # Baseline 캐시, 공통 화면 요소, Plotly 차트, AI 칸(ai_panel.py)
├── core/                      # 계산 코드, 화면 없음
│   ├── data_loader.py         # 원본 벤치마크, 운영 규칙, 시도 정의, 업체 CSV
│   ├── constraint_validator.py# 독립 시간·적재 재구성, V01~V09와 V11
│   ├── analytics.py           # 적재율 구간, cost-v1, DuckDB 테이블과 KPI SQL
│   ├── virtual_clock.py       # 시간 단위 → 가상 시각 표기
│   ├── route_optimizer.py     # OR-Tools 단일 노선 계산
│   ├── reassignment.py        # 업체 이동·노선 운행 제외·물량 변경 재생
│   ├── simulation.py          # Draft, 상태 판정, 기존 대비 비교, 예시 사례 S1~S3
│   ├── scenarios.py           # 저장안 스냅숏, 두 안 비교, 공용 문구, CSV·JSON
│   └── baseline_generator.py  # 부채꼴 Baseline 탐색, 개선 사례 탐색, 주소
├── ai/                        # AI Analyst: tools.py(맥락·읽기 전용 도구), analyst.py(질문 반복), prompts.py
├── scripts/
│   ├── build_demo_data.py     # data/demo/ 생성
│   └── run_ai_eval.py         # 실제 AI 평가(13문항)
├── data/
│   ├── raw/c101.txt           # 원본 벤치마크, 고치지 않음
│   ├── config/                # 운영 규칙, 시도 정의(sido.json)와 가상 주소 후보, AI 설정(ai_settings.json)
│   └── demo/<시도>/           # 시도별(seoul, gyeonggi, gyeongnam) 고정 Baseline과 개선 사례(생성 결과)
├── tests/                     # pytest
├── plan/                      # MVP 기획서
├── docs/phases/               # Phase 완료 기록
├── docs/ai-eval/              # 실제 AI 평가 결과
└── .streamlit/config.toml     # 화면 테마
```

## 문서

| 문서 | 내용 |
|------|------|
| `plan/milkrun_ops_lab_mvp_plan_v2.md` | MVP 기획서 v2.7: 데이터, KPI, 도메인 규칙, 화면, AI 정책, 수용 테스트, Stage 계획 |
| `docs/phases/phase-0.md` | Phase 0 기록: 용량 비교, 선택 Baseline, 개선 사례, S2·S3 결과, 결정 사항 |
| `docs/phases/phase-1.md` | Phase 1 기록: DuckDB 테이블·SQL KPI와 교차 검증, 가상 시각 규칙, 화면 구성, 결정 사항 |
| `docs/phases/phase-2.md` | Phase 2 기록: 조작 목록 재생 Draft, 상태 판정, Draft KPI SQL, 확인한 숫자(S1~S3), 시뮬레이션 화면, 결정 사항 |
| `docs/phases/phase-2.5.md` | Phase 2.5 기록: 시도 3곳 정의, 시도별 확인한 숫자(Baseline 비용, S1 절감, S2·S3 대상, 노선 주소), 결정 사항 |
| `docs/phases/phase-3.md` | Phase 3 기록: 저장안과 비교, AI 반복 구조, 확인한 숫자(SC-001, 물량 바꾼 SC-002), AI 평가 결과·비용, 결정 사항, 기획서와 다른 점 |
| `docs/ai-eval/eval-2026-11-19.md` | 실제 AI 평가: 13문항의 맥락·도구 호출·답·토큰·판정(모두 합격) |

## 현재 상태

<!-- phase-status:start -->
| Phase | Status | Deliverable |
|-------|--------|-------------|
| Phase 0 — 데이터·운영 규칙 확정 | ✅ 완료 | 고정 6노선 Baseline과 검증된 6 → 5 통합 사례(예상 비용 −13.5%), 스크립트·테스트로 재현 |
| Phase 1 — 분석과 현황 화면 | ✅ 완료 | DuckDB KPI, Baseline 전용 Overview·Route Management 화면 |
| Phase 2 — 핵심 시뮬레이터 | ✅ 완료 | Draft/Undo, 업체 이동·물량 변경, 노선 재계산·검증, Before/After 비교 |
| Phase 2.5 — 시도 확장 | ✅ 완료 | 서울·경기·경남 시도마다 6노선 Baseline·개선 사례·예시 사례, 세 화면의 시도 선택, 시도별 Draft |
| Phase 3 — 비교 및 AI | ✅ 완료 | 저장 복사본·내보내기가 있는 Scenario History, 가드레일을 갖춘 AI Analyst 패널 |
| Phase 4 — 데모 배포 | 📋 예정 | Secrets·요청 제한을 갖춘 Streamlit Community Cloud 데모 |
<!-- phase-status:end -->

## 한계점

- 저장안은 브라우저 세션에만 남는다(새로고침하면 사라지니 남기려면 내려받는다). 내려받은 JSON을 다시 올릴 수는 없다
- 노선을 운행 제외할 때 남은 업체는 직접 옮겨야 한다. 자동 분배·이동 후보 추천이 없고, 방문 순서를 손으로 바꿀 수 없다
- AI는 계산 결과를 설명만 하고 계획을 바꾸거나 시뮬레이션을 돌리지 못한다. 앱 전체 하루 질문 수는 서버 메모리에 있어 앱이 다시 시작하면 0부터다
- 데모 조건(용량 120)을 적용한 벤치마크 데이터이며 실제 배차 데이터가 아니다. 거리·시간은 벤치마크 단위다
- 주소는 방향으로 고른 가상 배치이고, 시군구 방위각은 근사값이다. 세 시도는 원본 FC 좌표 하나를 같이 쓴다
- 시도끼리 업체를 옮길 수 없고, 세 시도를 합친 합계나 시도끼리 비교하는 화면은 없다
- OR-Tools는 지역 탐색(greedy descent)으로 돌기 때문에 노선 결과의 최적성은 입증되지 않고, "해 없음"도 불가능의 입증이 아니다
- 재현이 보장되는 것은 고정 개선 사례 하나뿐이다. 다른 변경은 실패할 수 있다(예: 서울 S2의 S15 → R03 이동은 해를 찾지 못함)

---
<p align="center">Made with AI-assisted development</p>
