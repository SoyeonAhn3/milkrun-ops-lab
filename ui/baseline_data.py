"""화면이 함께 쓰는 Baseline 데이터 입구. 시나리오 인자 없이 고정 파일만 읽고, 서버 안에서 캐시한다.

st.cache_data는 호출마다 복사본을 주므로 화면이 받은 표를 고쳐도 다음 조회는 원본 그대로다.
시뮬레이션의 고정 입력(load_simulation_base)은 솔버 캐시를 세션 사이에 나누려고 st.cache_resource로 한 개를 둔다.
SimulationBase와 그 안의 값은 고치지 않는다(Draft는 조작 목록만 바꾼다).
"""
from pathlib import Path

import streamlit as st

from core.analytics import BaselineReport, baseline_report
from core.data_loader import load_rules
from core.simulation import SimulationBase, load_simulation_base as _load_simulation_base

ROOT = Path(__file__).resolve().parents[1]


@st.cache_data(show_spinner=False)
def load_baseline() -> BaselineReport:
    return baseline_report(ROOT / "data/demo/seoul", load_rules(ROOT / "data/config/operational_rules.json"))


@st.cache_resource(show_spinner=False)
def load_simulation_base() -> SimulationBase:
    return _load_simulation_base(ROOT / "data/demo/seoul", load_rules(ROOT / "data/config/operational_rules.json"))
