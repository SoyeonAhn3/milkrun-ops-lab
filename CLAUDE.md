# MilkRun Ops Lab

공개 벤치마크(Solomon VRPTW 25) 기반의 밀크런 6개 노선을 분석하고, 업체 재배정·노선 통합·물량 변경을 시뮬레이션해 제약 검증과 예상 비용을 비교하는 Streamlit 앱. 기획은 `plan/milkrun_ops_lab_mvp_plan_v2.md`를 따른다.

## 폴더 지도
아직 없는 폴더도 있다. 처음 파일을 둘 때 아래 자리에 만든다(기획서 9.1).
- `plan/`: 기획서. 현재 기획은 `milkrun_ops_lab_mvp_plan_v2.md` 하나다
- `core/`: 데이터 로딩, Baseline, KPI, 시나리오, 재배정, 경로 계산, 제약 검증, 비교. Streamlit 없이 실행·테스트할 수 있게 둔다
- `pages/`: Streamlit 화면 4개. 계산은 `core/`를 부르고 여기에 두지 않는다. 진입점 `app.py`는 루트에 둔다
- `ui/`: 여러 화면이 함께 쓰는 AI 패널과 차트
- `ai/`: AI Analyst, 도구, 프롬프트. 숫자는 도구가 돌려준 `core/` 계산 결과만 쓴다
- `data/raw/`: 내려받은 원본 데이터. 고치지 않는다
- `data/demo/`: 원본에서 가공한 데모 데이터, 고정한 Baseline과 개선 성공 사례
- `data/config/`: 운영 규칙과 위험 임계값
- `scripts/`: 데모 데이터를 만드는 스크립트
- `tests/`: pytest 테스트
- `docs/phases/`: Phase 완료 기록 `phase-<N>.md`. 기획서의 Stage N이 Phase N이다. 작성 시점 기록이며 현재 코드의 근거로 쓰지 않는다

## 파일 지도
- `plan/milkrun_ops_lab_mvp_plan_v2.md`: MVP 기획서 v2.2. 데이터, KPI, 도메인 규칙, 화면, AI 정책, 폴더 구조, 요구사항, 수용 테스트, Stage 계획
- `.claude/settings.json`: dev-harness의 끝낼 때 검사 hook과 권한 설정. Claude가 고치지 않는다
- `requirements.txt`: 라이브러리 목록, Python 3.12 기준 정확한 버전 고정. Streamlit Cloud 배포도 이 파일을 읽으므로 배포 때 Python 3.12를 고른다. 가상환경은 OneDrive 밖 `%USERPROFILE%\.venvs\milkrun-ops-lab`에 둔다
- `pyproject.toml`: pytest 설정만 둔다(`tests/` 수집, 루트를 import 경로에 추가)
- `.gitignore`: Secrets(`.env`, `.streamlit/secrets.toml`)와 Python 캐시 제외

## 하네스
- `.claude/quality.json`은 아직 없다. Stage 0에서 첫 테스트가 통과하면 Claude가 dev-harness README의 명령을 보여 주고 사용자가 `!`로 실행한다. Claude가 직접 만들지 않는다. 만든 뒤 이 절을 지우고 파일 지도에 `.claude/quality.json` 줄을 더한다.
