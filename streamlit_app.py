"""Hosted demo entry point (Streamlit Community Cloud).

    streamlit run streamlit_app.py

A hosted copy has no collector and no ESP32, so on first load this replays the
SIMULATED fixture fixtures/demo.csv (with its operator markers) into a fresh
SQLite file in the server's temp folder, then runs the normal read-only
dashboard against that file. Nothing here reads USB or live data.

For local use, keep running dashboard.py next to collector.py: that is unchanged.
"""

from __future__ import annotations

import io
import os
import runpy
import tempfile
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixtures" / "demo.csv"
MARKERS = HERE / "fixtures" / "demo_markers.csv"
DEMO_DB = Path(tempfile.gettempdir()) / "stp_sentinel_demo" / "demo.db"

DEMO_NOTE = ("Hosted demo: this page shows a SIMULATED replay of fixtures/demo.csv only. "
             "It is not connected to any ESP32 or USB feed and does not show live data.")


@st.cache_resource(show_spinner=False)
def build_demo_db() -> str:
    """Replay the SIMULATED fixture once per server process; return the database path."""
    from collector import Console, replay_csv
    from detector import DetectorSettings
    from storage import Store

    DEMO_DB.parent.mkdir(parents=True, exist_ok=True)
    tmp = DEMO_DB.with_suffix(".building.db")
    tmp.unlink(missing_ok=True)
    store = Store(tmp)
    try:
        replay_csv(FIXTURE, store=store, settings=DetectorSettings(), label="SIMULATED",
                   paced=False, markers_path=MARKERS, keys=False,
                   console=Console(verbose=False, stream=io.StringIO()),
                   note="Hosted demo: SIMULATED fixture replayed on first load.")
        # Plain rollback journal: a finished single file the read-only dashboard can open
        # without the collector's WAL side files.
        store.conn.execute("PRAGMA journal_mode=DELETE")
    finally:
        store.close()
    os.replace(tmp, DEMO_DB)
    return str(DEMO_DB)


os.environ["STP_SENTINEL_DB"] = build_demo_db()
os.environ["STP_SENTINEL_DEMO_NOTE"] = DEMO_NOTE
runpy.run_path(str(HERE / "dashboard.py"), run_name="__main__")
