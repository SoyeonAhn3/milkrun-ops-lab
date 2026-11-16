"""화면이 함께 쓰는 Baseline 데이터 입구. 시나리오 인자 없이 시도 key로 고정 파일만 읽고, 서버 안에서 캐시한다.

st.cache_data는 호출마다 복사본을 주므로 화면이 받은 표를 고쳐도 다음 조회는 원본 그대로다.
시뮬레이션의 고정 입력(load_simulation_base)은 솔버 캐시를 세션 사이에 나누려고 st.cache_resource로 시도마다 한 개를 둔다.
SimulationBase와 그 안의 값은 고치지 않는다(Draft는 조작 목록만 바꾼다).
"""
from pathlib import Path

import streamlit as st

from core.analytics import BaselineReport, baseline_report
from core.data_loader import Sido, load_rules, load_sidos as _load_sidos
from core.simulation import SimulationBase, load_simulation_base as _load_simulation_base

ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "data/config/operational_rules.json"


@st.cache_data(show_spinner=False)
def load_sidos() -> tuple[Sido, ...]:
    return _load_sidos(ROOT / "data/config/sido.json")


@st.cache_data(show_spinner=False)
def load_baseline(sido_key: str) -> BaselineReport:
    return baseline_report(ROOT / "data/demo" / sido_key, load_rules(RULES_PATH))


@st.cache_resource(show_spinner=False)
def load_simulation_base(sido_key: str) -> SimulationBase:
    return _load_simulation_base(ROOT / "data/demo" / sido_key, load_rules(RULES_PATH))


def sido_of_route(route_id: str) -> str | None:
    """그 노선이 있는 시도 key. 어느 시도에도 없으면 None."""
    return next((s.key for s in load_sidos() if route_id in set(load_baseline(s.key).routes.route_id)), None)
