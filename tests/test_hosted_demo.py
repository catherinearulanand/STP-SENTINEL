"""Hosted demo entry point (streamlit_app.py). Data is SIMULATED."""
import os
from pathlib import Path

import pytest

import storage

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def demo_app():
    from streamlit.testing.v1 import AppTest
    saved = {k: os.environ.get(k) for k in ("STP_SENTINEL_DB", "STP_SENTINEL_DEMO_NOTE")}
    yield AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=60)
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_hosted_demo_opens_with_simulated_history(demo_app):
    at = demo_app.run()
    assert not at.exception
    assert any("SIMULATED replay" in w.value and "not connected" in w.value for w in at.warning)
    labels = {m.label: m.value for m in at.metric}
    assert labels["Run status"] == "COMPLETE" and labels["Baseline"] == "12.00 kPa"
    assert any("Last recovery at 64.0 s" in i.value for i in at.info)

    conn = storage.connect_readonly(os.environ["STP_SENTINEL_DB"])
    runs = storage.list_runs(conn)
    assert len(runs) == 1 and runs["source_label"].iloc[0] == "SIMULATED"
    ev = storage.events(conn, runs["run_id"].iloc[0])
    assert list(ev[ev.kind.isin(["ALERT", "RECOVERY"])]["elapsed_s"]) == [54.0, 64.0]
    with pytest.raises(Exception):
        conn.execute("DELETE FROM readings")
    conn.close()

    at.run()                                  # a refresh must not add another run
    assert not at.exception
    conn = storage.connect_readonly(os.environ["STP_SENTINEL_DB"])
    assert len(storage.list_runs(conn)) == 1
    conn.close()


def test_local_dashboard_has_no_demo_banner(tmp_path):
    from streamlit.testing.v1 import AppTest
    os.environ.pop("STP_SENTINEL_DEMO_NOTE", None)
    os.environ["STP_SENTINEL_DB"] = str(tmp_path / "none.db")
    at = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=60).run()
    assert not at.exception
    assert not any("Hosted demo" in w.value for w in at.warning)
