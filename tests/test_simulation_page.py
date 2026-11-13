from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "app.py")
SIM_PAGE = "pages/simulation.py"


def run_page(page=SIM_PAGE, route=None):
    at = AppTest.from_file(APP, default_timeout=60)
    if route is not None:
        at.query_params["route"] = route
    at.switch_page(page)
    at.run()
    assert not at.exception, at.exception
    return at


def page_text(at):
    """HTML·마크다운·캡션·제목·알림 글을 하나로(사이드바 포함)."""
    kinds = (at.html, at.markdown, at.caption, at.title, at.subheader, at.info, at.warning, at.error, at.success)
    return "\n".join(e.value for kind in kinds for e in kind)


def test_simulation_page_opens_with_draft_badge():
    text = page_text(run_page())
    assert "변경안 · 시뮬레이션" in text and "현재 운영 · Baseline" not in text
