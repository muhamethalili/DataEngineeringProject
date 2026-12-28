"""Smoke test of the Streamlit dashboard: the whole script runs on a built warehouse without raising."""
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def test_dashboard_script_runs_on_a_built_warehouse(synthetic_db, monkeypatch):
    monkeypatch.setenv("PRISTINA_DB", str(synthetic_db))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert len(at.markdown) > 0 or len(at.subheader) > 0


def test_dashboard_shows_a_clear_message_without_a_database(tmp_path, monkeypatch):
    monkeypatch.setenv("PRISTINA_DB", str(tmp_path / "missing.duckdb"))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert any("No results database" in str(e.value) for e in at.error)
