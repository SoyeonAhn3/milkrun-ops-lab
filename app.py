"""Streamlit 진입점. 메뉴를 만들고 고른 화면을 실행한다. 공통 사이드바는 각 화면이 ui/components.sidebar로 그린다."""
import streamlit as st

st.set_page_config(page_title="MilkRun Ops Lab", layout="wide")

pg = st.navigation([
    st.Page("pages/overview.py", title="운영 현황", icon=":material/dashboard:", default=True),
    st.Page("pages/route_management.py", title="노선 상세", icon=":material/route:"),
])
pg.run()
