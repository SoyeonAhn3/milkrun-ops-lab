# MilkRun Ops Lab

공개 벤치마크(Solomon C101) 기반으로 서울·경기·경남 시도마다 밀크런 6개 노선을 분석하고, 업체 재배정·노선 통합·물량 변경을 시뮬레이션해 제약 검증과 예상 비용을 비교하는 Streamlit 앱. 기획은 `plan/milkrun_ops_lab_mvp_plan_v2.md`를 따른다.

## 폴더 지도
아직 없는 폴더도 있다. 처음 파일을 둘 때 아래 자리에 만든다(기획서 9.1).
- `plan/`: 기획서. 현재 기획은 `milkrun_ops_lab_mvp_plan_v2.md` 하나다
- `core/`: 데이터 로딩, Baseline, KPI, 시나리오, 재배정, 경로 계산, 제약 검증, 비교. Streamlit 없이 실행·테스트할 수 있게 둔다
- `pages/`: Streamlit 화면 4개. 계산은 `core/`를 부르고 여기에 두지 않는다. 진입점 `app.py`는 루트에 둔다
- `ui/`: 여러 화면이 함께 쓰는 Baseline 데이터 캐시, 공통 화면 요소, 차트, (Phase 3) AI 패널
- `ai/`: AI Analyst, 도구, 프롬프트. 숫자는 도구가 돌려준 `core/` 계산 결과만 쓴다
- `data/raw/`: 내려받은 원본 데이터. 고치지 않는다
- `data/demo/`: 원본에서 가공한 데모 데이터. 시도마다 폴더 하나(`data/demo/<시도 key>/`)에 고정한 Baseline과 개선 성공 사례
- `data/config/`: 운영 규칙과 위험 임계값, 시도 정의(가상 주소 후보 포함)
- `scripts/`: 데모 데이터를 만드는 스크립트
- `tests/`: pytest 테스트
- `.superpowers/`: Stage 진행 중의 설계 문서(`specs/`)와 구현 계획(`plans/`). Git에 넣지 않고 Stage가 끝나면 지운다. 남길 결정은 Phase 완료 기록에 옮긴다
- `docs/phases/`: Phase 완료 기록 `phase-<N>.md`. 기획서의 Stage N이 Phase N이다(Stage 2.5 → `phase-2.5.md`). 작성 시점 기록이며 현재 코드의 근거로 쓰지 않는다

## 파일 지도
- `plan/milkrun_ops_lab_mvp_plan_v2.md`: MVP 기획서 v2.6. 데이터, KPI, 도메인 규칙, 화면, AI 정책, 폴더 구조, 요구사항, 수용 테스트, Stage 계획
- `README.md`, `README_ko.md`: 프로젝트 소개(영어·한국어). 데이터 출처, 데모 조건, 실행 방법, Phase 상태 표, 한계. Phase가 끝나면 `readme-update`로 갱신한다
- `docs/phases/phase-0.md`: Phase 0 완료 기록. 원본 출처·해시, 용량 비교표, 선택 Baseline, 개선 사례, S2·S3 결과, 가상 주소 대응, 남길 결정
- `docs/phases/phase-1.md`: Phase 1 완료 기록. DuckDB 테이블·SQL KPI와 교차 검증(허용 오차), 가상 시각 규칙, 화면 구성, 남길 결정, Phase 2로 넘기는 것
- `docs/phases/phase-2.md`: Phase 2 완료 기록. 조작 목록 재생 구조, 상태 판정, Draft KPI SQL, 확인한 숫자(S1~S3, Undo, S13), 시뮬레이션 화면 구성, 남길 결정, 기획서와 다른 점, Phase 3로 넘기는 것
- `docs/phases/phase-2.5.md`: Phase 2.5(시도 확장) 완료 기록. 시도별 확인한 숫자(Baseline 비용, S1 절감, S2·S3 대상, 노선 주소), 남길 결정, Phase 3로 넘기는 것
- `.claude/settings.json`: dev-harness의 끝낼 때 검사 hook과 권한 설정. Claude가 고치지 않는다
- `.claude/quality.json`: 끝낼 때 검사 명령. 가상환경 Python으로 전체 pytest를 돌리고 JUnit 보고서를 남긴다. Claude가 고치지 않는다
- `requirements.txt`: 라이브러리 목록, Python 3.12 기준 정확한 버전 고정. Streamlit Cloud 배포도 이 파일을 읽으므로 배포 때 Python 3.12를 고른다. 가상환경은 OneDrive 밖 `%USERPROFILE%\.venvs\milkrun-ops-lab`에 둔다
- `pyproject.toml`: pytest 설정만 둔다(`tests/` 수집, 루트를 import 경로에 추가)
- `.gitignore`: Secrets(`.env`, `.streamlit/secrets.toml`), `.superpowers/`, Python 캐시 제외
- `.gitattributes`: `data/raw/`를 줄바꿈 변환에서 뺀다. 이 저장소는 `core.autocrlf=true`라 없으면 원본 해시가 바뀐다
- `data/raw/c101.txt`: Solomon C101 원본. 출처 `https://raw.githubusercontent.com/CervEdin/solomon-vrptw-benchmarks/main/c/1/c101.txt`, SHA-256 `bb9cc415…cf077`(테스트가 확인). 앞 25개 고객을 업체로 쓴다
- `data/config/operational_rules.json`: 운영 규칙·위험 임계값·용량 후보·가상 시각 표시 설정·동선 확인 필요 배수(`detour_alert_ratio`, 표시용)·버전. 키 이름이 `OperationRules` 필드 이름이다
- `data/config/ai_settings.json`: AI 모델·effort·`max_tokens`·질문당 도구 왕복 상한·질문 한도(세션, 앱 전체 하루). 운영 규칙(버전이 붙은 계산 기준)과 섞지 않으려고 따로 둔다
- `data/config/sido.json`: 시도 3곳(서울·경기·경남) 정의. key(데이터 폴더 이름), 이름, 원본 고객 번호, 노선 번호 시작, FC 시·구(가상), 시·구 후보·방위각(동쪽 0°, 반시계). 실제 지명이지만 가상 배치 주소다
- `core/data_loader.py`: 원본 Solomon 파싱(고객 100곳, 고객 n → `Sn`, `supplier_id`), 시도 정의 읽기(`load_sidos` → `Sido`)와 시도 업체 거르기(`sido_suppliers`), JSON 파일 읽기(`read_json`, UTF-8: 운영 규칙·시도 정의·고정 데모 파일이 모두 쓴다), 운영 규칙 읽기, 업체 CSV 쓰기·읽기(UTF-8). `Supplier`, `Depot`, `OperationRules`, `AddressCandidate`
- `core/virtual_clock.py`: 시간 단위를 가상 시각 글자로(`to_clock`, `to_duration`, `to_exact_duration`, `to_clock_range`). 음수 길이는 `−12분`. 06:00 시작·1 시간 단위 = 30초, 분 단위 사사오입(0.5분 올림), 기준값은 초까지. 표시만 하고 계산·저장은 시간 단위
- `core/constraint_validator.py`: 솔버와 독립된 경로 시간·적재 재구성(`reconstruct_route`)과 필수 제약 V01~V09와 V11(운행 노선 업체 최소 3곳) 검증(`validate_route`, `validate_plan`). 위반은 `Violation` 목록으로 돌려준다
- `core/analytics.py`: 적재율(`load * 100 / capacity`)과 구간(저적재 < 50%, Capa 위험 ≥ 90%), 비용 cost-v1(활성 노선 고정비 + 거리 × 거리당 비용), 전체 적재율. DuckDB 테이블 4개(§3.4 이름: `suppliers`, `vehicles`, `operation_config`, `baseline_stops`, `open_baseline_db`)와 노선별·방문별·전체 KPI SQL(`baseline_report` → `BaselineReport`). SQL은 방문 표 이름을 받고(`kpi_frames`), 시뮬레이션 계획은 같은 SQL을 메모리 DB `draft_stops`로 돌린다(`plan_kpis`). 업체 0곳 운행 노선도 1행. 노선 행에 가장 작은 상차 시작 여유 `min_pickup_slack`(방문 없으면 NULL)
- `core/route_optimizer.py`: OR-Tools 단일 노선 방문 순서 계산(`RouteSolver`, 업체·물량 묶음별 캐시, 물량만 바꾼 솔버 `with_suppliers`가 캐시 공유). 100배 정수화·이동시간 올림, 시간제한 없음(결정적). 결과는 FOUND / NO_SOLUTION_FOUND / INFEASIBLE(수요 > 용량) / ERROR이고, FOUND는 독립 검증을 통과한 것만
- `core/reassignment.py`: 사용자 조작 재생. `MoveSupplier`, `DeactivateRoute`, `ChangeDemand`를 차례로 적용(`assign`: 솔버 없는 배정·물량, 잘못된 조작은 `ValueError`)하고 손댄 노선만 다시 계산한 뒤 전체 검증(`apply_operations` → `ReplayResult`). 조작 JSON 왕복(`operation_to_json`/`operation_from_json`: 고정 파일과 저장안의 조작, `change_demand` 포함)
- `core/baseline_generator.py`: FC 기준 각도 정렬, 부채꼴 6노선 Baseline 전수 탐색(`search_capacity`, 노선·차량 번호는 `first_route_no`부터), 저적재 노선 제거 개선 사례 탐색(`find_improvement`), 노선별 가상 주소 배정(`assign_addresses`)
- `core/simulation.py`: 시뮬레이션 계산. `load_simulation_base`(Baseline 계획·업체·솔버·KPI. 화면이 서버 캐시에 두므로 조작 객체는 넣지 않는다), `Draft`(조작 목록 + revision + 마지막 결과: add/undo/reset/run, status, can_save), 상태 판정 `decide_status`, Baseline 비교 `compare`(`Comparison.diff`: 예상 − 기존), 물량 바꾼 업체 `demand_changes`(경로 KPI 없는 결과에도), 손댄 노선 전후 `route_deltas`(동선 확인 필요), 위험 변화 `risk_changes`, 가까운 업체 거리 `nearest_supplier`, 옮긴 업체 `moved_suppliers`, 예시 사례 S1~S3(`scenario_targets`: Capa 위험 노선 업체의 이동을 가까운 순으로 시험해 처음 해 미발견이 S2, 물량 +30%가 용량을 넘는 첫 업체가 S3, 없으면 `ScenarioNotFound`. 데모 스크립트와 공유, 예시 사례 조작은 부를 때 만든다 `preset_operations`, `apply_preset`). 조작 목록으로 새 Draft 시작·실행 `start_from`(예시 사례·저장안 다시 편집, 세션에 남은 예전 코드의 Draft를 쓰지 않으려고 지금 코드의 Draft로 새로)
- `core/scenarios.py`: 저장안. Baseline·편집 중인 안·저장안을 같은 모양의 바뀌지 않는 묶음 `PlanSnapshot`으로(`baseline_snapshot`, `draft_snapshot`: 실행 전이면 배정 미리보기, 경로 KPI 없으면 노선·물량과 사유만). 세션에 오래 남으므로 조작은 JSON 사전, 표는 레코드 목록(NaN → None)으로 둔다. 저장(`save_snapshot`: VALIDATED만), ID `next_plan_id`(세션 안 SC-001부터, 시도 무관), 저장한 revision `saved_id`, 저장하지 않은 편집 `has_unsaved_edits`, 다시 편집 `draft_from_snapshot`. 두 안 비교 `compare_snapshots`(수요 조건은 고른 두 안 사이, KPI 없거나 시도가 다르면 ValueError), 숫자 표 `comparison_table`, 저장 목록 `plan_list`, 변경 요약 `change_summary`(Baseline과 최종 노선·물량 차이), 바뀐 업체 수 `moved_count`, 화면·AI·내려받기가 함께 쓰는 글(상태 `STATUS_TEXT`, 노선 적재 구간·위험 `ROUTE_STATUS_TEXT`, 성과 문구 `outcome_text`(기획서 §4.1)와 그 기준 글 `reference_name`, `demand_text`, `conditions_text`, `plan_label`), 업체별 물량 차이 `demand_differences`. 비교 내려받기 `comparison_csv`(UTF-8 BOM, 표 → 비교 대상·조건·수요·성과 문구 → 예상값 표시 `EXPORT_NOTE`), `comparison_json`(두 안의 묶음 전체와 비교 조건)
- `ai/tools.py`: AI 맥락 `AIContext`(화면·시도·볼 수 있는 계획 = 허용 목록·기본 대상·노선, 대화 기준 `key()`, 패널 기준 글 `label()`)과 읽기 전용 도구 3개(`TOOLS`, `strict`: `get_operation_summary`, `get_route_details`, `compare_scenarios`). `run_tool`은 입력을 스키마로 먼저 검사하고 맥락 밖 계획·노선, 맞지 않는 입력 버전, 형식 오류를 `입력 오류` is_error 결과로 돌려준다(그 밖의 예외는 올린다). 경로 KPI가 없는 계획은 거리·비용·시각 없이 상태와 적재 미리보기만. 숫자는 PlanSnapshot 값을 화면 서식대로 반올림, 시각은 가상 시각 글자. 키가 없을 때의 계산 결과 요약 `fallback_summary`(도구와 같은 함수)
- `ai/analyst.py`: AI 설정 `AISettings`·`load_ai_settings`, 질문 하나를 도구 왕복과 함께 묻는 `ask`(클라이언트는 밖에서 넣는다. 응답 `content`를 받은 그대로 대화에 붙이고, 도구 왕복 상한에 닿으면 `tool_choice` none으로 답만 받음, `max_tokens`·`refusal`은 대화에 남기지 않음, API 예외는 올린다) → `Answer`, 질문 한도 사유 `limit_reason`, 키 없음 문구 `NO_KEY`. Streamlit을 쓰지 않는다
- `ai/prompts.py`: 시스템 프롬프트 `system_prompt`(화면·시도·볼 수 있는 계획 ID와 입력 버전·기본 대상, 판정 기준, 기획서 §8.2 정책, §7.7 답 구조). 검증 상태·숫자는 넣지 않는다(실행해도 프롬프트가 같아야 캐시와 대화가 이어진다)
- `app.py`: Streamlit 진입점. `st.navigation`에 화면(운영 현황(기본), 노선 상세, 시뮬레이션, 시나리오 기록)을 등록하고 고른 화면을 실행한다. 기본 메뉴는 숨기고(`position="hidden"`) 메뉴 링크는 공통 사이드바가 그린다. 실행은 저장소 루트에서 `streamlit run app.py`
- `.streamlit/config.toml`: 테마(밝은 바탕, 강조색 `#256abf`, 글꼴 Noto Sans KR)
- `ui/baseline_data.py`: 시도 정의 `load_sidos()`, `load_baseline(sido_key)` — `st.cache_data`로 캐시한 시도별 `BaselineReport`. 시나리오 인자 없는 유일한 Baseline 입구이고 호출마다 복사본을 준다. 시뮬레이션 고정 입력 `load_simulation_base(sido_key)`는 솔버 캐시를 세션 사이에 나누려고 `st.cache_resource`로 시도마다 하나. 노선 ID → 시도 key `sido_of_route`
- `ui/components.py`: 화면 공통 요소. 안내 문구 `NOTICE`, 상태 이름(`route_statuses`, 글은 `core.scenarios.ROUTE_STATUS_TEXT`)과 배지, 제목+배지(`page_title`: Baseline 배지 또는 `DRAFT_BADGE`), KPI 카드, 칸 제목, 적재율 막대(`load_bar`, 색 `BAR_COLORS`), 시뮬레이션·기록 화면 경로 `SIM_PAGE`, `HISTORY_PAGE`, 공통 사이드바(`sidebar`, 각 화면이 부름: 앱 이름 → 메뉴 링크 4개 → 데이터 기준 `Solomon C101 80곳 · 시도 3곳`). 시도 선택 상자(`sido_select`, FC 표시 `FC <시·구> (가상)`은 화면이 자리를 정해 그린다: 고른 시도는 위젯과 별도의 세션 키 `sido`라 화면끼리 이어지고, 위젯 키는 `sido_pick`). 아이콘은 SVG 데이터 이미지(`svg_icon`, `st.html`이 `<svg>`를 지우기 때문)
- `pages/overview.py`: 운영 현황. 제목 옆 시도 선택, 고른 시도의 KPI 5개, 위험 카드(Capa 위험 → 저적재 → 마감 임박), 노선별 현황 표(표 안 적재율 막대, 행마다 `상세 보기` 링크), `시뮬레이션 시작` 링크. 계산하지 않는다
- `pages/route_management.py`: 노선 상세. 제목·배지 바로 옆 시도·노선 드롭다운, 그 오른쪽 `FC <시·구> (가상)`과 `가상 배치 주소 · 실제 위치 아님`(세션 키 `sido`·`baseline_route`, 주소창 `route`: 처음 들어올 때만 읽고 그 노선의 시도가 우선, 잘못된 값이면 서울 R01), KPI 5개, `이 노선 시뮬레이션` 링크(주소창 `route`로 출발 노선 전달), 경로도, 제약 검토, 타임라인, 업체 목록. 계산하지 않는다
- `pages/simulation.py`: 시뮬레이션(Simulation Studio). 제목 옆 시도 선택, 고른 시도의 노선·업체만 다룬다. Draft는 시도마다 세션 `sim_draft_<시도 key>`. 주소창 `route`는 한 번만 읽어 그 노선의 시도·출발 노선으로 쓰고 지운다. 맨 위 상태 배지·예시 사례 S1~S3(버튼 글은 그 시도의 `preset_operations`에서)·Undo·초기화·이름 칸과 `저장`(VALIDATED이고 그 revision을 아직 저장하지 않았을 때만. 세션 `saved_plans`에 모든 시도의 저장안을 저장 순으로, 저장 뒤 `저장됨 · SC-001`) → 세 칸(변경 작업 | 전체 경로도 | 노선 현황) → 손댄 노선 전후 → 전체 비교·위험 변화 → 탭(타임라인, 노선 변경, 제약 검사). Baseline은 화면 글에서 `기존`, 계산 결과는 `예상`. 상태 글·성과 문구·수요 줄은 `core.scenarios`의 공용 함수. 선택 상자 값은 브라우저가 보이는 글자로 보낼 수 있어 `chosen`으로 ID로 되돌린다. 물량 변경 업체 선택지는 바뀌지 않는 원래 물량을 보인다(글자가 바뀌면 업체 선택 콜백이 잘못 불린다). 계산은 `core.simulation`만 부른다
- `pages/scenario_history.py`: 시나리오 기록(Scenario History). 제목 옆 시도 선택, 이 세션 저장안은 세션에만 남는다는 안내, 고른 시도의 저장 목록(Baseline + 저장안), 두 안 비교(선택 상자 `hist_ref`·`hist_target`, 값은 plan_id, 지금 선택지에 없으면 기준 Baseline·대상 가장 최근 저장안): 숫자 표, 비교 조건·수요·성과 문구, `<ID> 복사하여 다시 편집`(대상이 Baseline이면 잠김. 그 시도 Draft에 저장하지 않은 편집이 있으면 화면 안 확인 상자, 세션 `reedit_pending`. 본문에서 `st.switch_page`로 시뮬레이션 화면), 비교 CSV·JSON 내려받기. 계산은 `core.scenarios`만 부른다
- `ui/charts.py`: Plotly 그림. 경로도(`route_map`: 노선 자동 확대·축 1:1, 방문 순서 번호, 주변 다른 노선 업체 켜고 끄기: 그 노선 색과 업체 ID)와 방문 순서 타임라인(`route_timeline`: 이동·대기·상차·상차 가능 시간 막대, 가상 시각 눈금과 마감선), 시뮬레이션의 전체 노선 경로도(`plan_map`). 노선 색은 시도 안 순서대로 6색을 다시 쓴다(`route_color`, `ROUTE_COLORS`). `plan_map`: 실행 뒤 바뀐 노선은 기존 점선 + 예상 실선, 고른 업체·대상 노선 강조). 시안 색을 따른다
- `scripts/build_demo_data.py`: 데모 데이터 생성. 저장소 루트에서 `python -m scripts.build_demo_data`. 시도마다 용량 후보 비교표 출력 → 세 시도 모두 통과한 용량 선택(`choose_capacity`, 없으면 `CapacityNotFound`로 멈춤) → 시도마다 가상 주소 → `data/demo/<시도 key>/` 4개 파일 → S2·S3 상태 출력(`describe_scenarios`, 대상은 `core.simulation.scenario_targets`, 화면 예시 사례와 같은 규칙). 다시 돌려도 같은 파일이 나온다
- `data/demo/<시도 key>/suppliers.csv`: 그 시도 업체(서울 25곳·경기 27곳·경남 28곳, 원본 값 + 가상 배치 주소 `sido`, `sigungu`). 생성 결과라 손으로 고치지 않는다
- `data/demo/<시도 key>/vehicles.csv`: 차량 6대(서울 V01~V06·경기 V07~V12·경남 V13~V18)와 노선·용량·비용 기준. 생성 결과
- `data/demo/<시도 key>/baseline_routes.json`: 고정 Baseline 6노선(서울 R01~R06·경기 R07~R12·경남 R13~R18, 방문 순서, 재구성 시각, 적재율·구간, 거리, 비용, 검증 결과). 생성 결과
- `data/demo/<시도 key>/known_improvement.json`: 고정 개선 성공 사례(사용자 조작 순서, 전후 KPI, 최종 노선, 절감액, 양쪽 검증). 생성 결과
- `tests/conftest.py`: 공용 fixture. `make_rules`(손계산용 규칙, FC (0,0)·마감 100), `hand_suppliers`(손계산 업체 A, B)
- `tests/test_data_loader.py`: 원본 해시·줄바꿈 제외, 파싱(100곳), 시도 정의(3곳·고객 번호 겹침 없음·시·구 후보)·시도 업체 거르기, 규칙과 원본 FC 일치, 동선 확인 필요 배수, 한글 주소 CSV 왕복
- `tests/test_virtual_clock.py`: 사사오입, 시간 길이·기준값·범위 표기, 음수 길이, 반올림이 순서를 뒤집지 않음, Baseline 6노선 복귀·마감 여유 표기
- `tests/test_constraints.py`: 손계산 경로 재구성, V01·V02·V03·V06·V07·V08·V09·V11 통과·실패
- `tests/test_analytics.py`: 적재율 경계(50%·90%), 비용, 전체 적재율, SQL = Python = 고정 파일 교차 검증, 위반·경계 판정(손계산 폴더), Draft KPI(`plan_kpis`) = Python·업체 0곳 운행 노선·바뀐 물량, 노선별 최소 상차 시작 여유 = Python
- `tests/test_routing.py`: 시간창이 강제하는 순서, 용량 초과 불가능, 해 없음, 정수화 반올림 방지, 독립 검증, 캐시(물량 구분)
- `tests/test_reassignment.py`: 이동 시 영향 노선만 재계산, 업체 남은 노선 제외는 V09, 통합 성공, 물량 변경 재계산·용량 초과, 잘못된 조작 거부, 고정 파일 조작 읽기
- `tests/test_charts.py`: 경로도 번호 = 방문 순서, 자동 확대 범위·축 비율, 다른 노선 업체 켜고 끄기·노선 색과 ID, 노선 색이 시도마다 반복, 타임라인 막대 = 저장된 방문 시각, 대기 없는 노선에 빈 대기 막대 없음, 전체 경로도(실행 전 기존 경로·점 색, 실행 뒤 기존 점선·예상 실선, 강조)
- `tests/test_pages.py`: AppTest 화면 테스트. Baseline 캐시 복사본, 운영 현황 첫 화면·KPI·위험 카드·표 행 순서·노선 링크·시도 전환, 노선 상세 기본 R01·시도 전환·FC 표시 자리(가상 배치 주소 문구 바로 왼쪽)·주소창 노선의 시도·다른 화면에서 고른 시도·잘못된 주소창 값·6노선 렌더·R05 업체 표와 문구, 사이드바 앱 이름이 메뉴 위·시뮬레이션 링크, 현황 화면의 시뮬레이션 링크, 아이콘이 HTML 필터를 통과
- `tests/test_simulation.py`: S1 재현·Undo V11·V09, S2 해 미발견·S3 불가능, 코드를 다시 읽은 뒤에도 예시 사례 동작, S2·S3 대상 규칙(서울 그대로, 없으면 멈춤, 솔버 오류면 멈춤), 손댄 노선만 재계산·누적 재계산, revision과 저장 잠김, 초기화, 수요 비교 조건, 해 없는 결과의 물량 변화, 비교 차이, 옮긴 업체, 솔버 예외 ERROR, Baseline 불변, 비용 검산, 노선 전후(물량만 바꾼 노선 포함)·동선 확인 필요, 위험 변화, 가까운 업체
- `tests/test_simulation_page.py`: AppTest 시뮬레이션 화면. Draft 배지, S1·S2·S3 버튼, 물량 변경 직후 시도 전환·입력한 물량 유지, 재편집 뒤 미검증·저장 잠김, Undo V11, 가능한 조작만 선택지, 비워진 출발 노선, 주소창 출발 노선, 현황 화면 불변, 화면 이동 뒤 Draft 유지, 선택지 정보·거리 가늠값, 시도별 예시 사례 글·시도마다 따로 남는 Draft·다른 시도 주소창 노선·시도 바꾼 뒤 예전 선택 상자 값, 노선 전후·위험·기존/예상 문구, 경로도·타임라인, 빠진 업체 취소선, 예전 선택지 글자 → ID, 이전 결과에 검증 통과 문구 없음, 버튼이 세션의 최신 Draft로 동작, 물량 입력이 사례 물량을 따름
- `tests/test_scenarios.py`: 스냅숏(Baseline = 고정 숫자, 저장안은 뒤 편집에 불변, VALIDATED만 저장, 실행 전 배정 미리보기), ID·저장한 revision·저장하지 않은 편집, 다시 편집 재현·코드를 다시 읽은 뒤에도 동작, 두 안 비교 표·문구(Baseline 대비, 저장안끼리의 수요 조건, 총량이 같아도 업체별 다르면 다름), KPI 없거나 시도가 다르면 거부, 저장 목록, CSV(BOM·조건·예상값 표시)·JSON
- `tests/test_scenario_history_page.py`: AppTest 시나리오 기록 화면. 빈 기록, Baseline vs 저장한 S1 비교, 같은 안 둘 경고, 고른 시도의 저장안만, 시도를 바꾸면 선택 기본값, 사이드바 메뉴 링크, 다시 편집(시뮬레이션으로 이동, 저장하지 않은 편집이 있을 때만 확인·취소, Baseline 대상은 잠김, 다시 편집 뒤 편집해도 저장안 불변), 내려받기 버튼 2개
- `tests/test_ai_tools.py`: 도구 정의(strict·필수 입력), 도구 숫자 = 화면 숫자, 저장안 변경 요약, 예전 입력 버전 거부, 미실행 Draft는 경로 숫자 없음, 다른 시도 노선·없는 계획·빠진/남는 키·형식·없는 도구 거부, 가상 시각, 운행 제외 노선, 비교 도구 = 기록 화면, 미검증 안 비교에 성과 문구 없음, 도구가 스냅숏을 바꾸지 않음, 맥락 key·label, 화면별 계산 결과 요약, 설정 파일
- `tests/test_ai_analyst.py`: 가짜 클라이언트(`FakeClient`, 화면 테스트도 씀)로 질문 반복. 도구 결과가 다음 호출에, 잘못된 도구 입력은 is_error 결과, 도구 왕복 상한 뒤 tool_choice none, refusal·max_tokens는 대화에 안 남음, 이어 묻기는 앞 턴 그대로, API 오류에 대화 불변, 처리하지 않는 stop_reason은 예외, 시스템 프롬프트 내용(검증 상태 없음), 질문 한도 사유
- `tests/test_baseline.py`: 각도 정렬(±180° 경계), 용량 120 탐색 결과가 사전 정확 탐색과 일치, 노선 번호 시작, 주소 배정, 솔버 오류를 "해 없음"으로 세지 않고 멈춤
- `tests/test_demo_data.py`: 용량 선택 규칙(모든 시도 통과), S2·S3 대상이 없는 시도가 있으면 아무 파일도 쓰지 않음, 시도 사이 업체·노선·차량 ID 겹침 없음, 시도마다 고정 파일 검사(6노선·그 시도 업체 1회·제약 통과·부채꼴·위험 혼합·숫자 재계산·주소·차량), 개선 사례 재현, 재생성 일치, S2 해 미발견·S3 불가능
