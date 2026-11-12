"""두 화면이 함께 쓰는 Baseline 데이터 입구. 시나리오 인자 없이 고정 파일만 읽고, 서버 안에서 캐시한다.

st.cache_data는 호출마다 복사본을 주므로 화면이 받은 표를 고쳐도 다음 조회는 원본 그대로다.
"""
from pathlib import Path

import streamlit as st

from core.analytics import BaselineReport, baseline_report
from core.data_loader import load_rules

ROOT = Path(__file__).resolve().parents[1]


@st.cache_data(show_spinner=False)
def load_baseline() -> BaselineReport:
    return baseline_report(ROOT / "data/demo", load_rules(ROOT / "data/config/operational_rules.json"))
