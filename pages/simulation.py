"""시뮬레이션(Simulation Studio): Baseline에서 업체 이동·노선 운행 제외·물량 변경을 쌓고 검증해 비교한다."""
from ui.baseline_data import load_baseline
from ui.components import DRAFT_BADGE, FLASK, notice, page_title, sidebar

report = load_baseline()
sidebar(report.versions)
page_title("시뮬레이션", DRAFT_BADGE, FLASK)
notice()
