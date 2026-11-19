"""Streamlit 진입점. 화면을 등록하고 고른 화면을 실행한다.

기본 메뉴는 숨긴다. 메뉴 위에 앱 이름을 두려고 메뉴 링크까지 각 화면이 ui/components.sidebar로 그린다.
"""
import streamlit as st

st.set_page_config(page_title="MilkRun Ops Lab", layout="wide")

pg = st.navigation([
    st.Page("pages/overview.py", title="운영 현황", default=True),
    st.Page("pages/route_management.py", title="노선 상세"),
    st.Page("pages/simulation.py", title="시뮬레이션"),
    st.Page("pages/scenario_history.py", title="시나리오 기록"),
], position="hidden")
pg.run()
