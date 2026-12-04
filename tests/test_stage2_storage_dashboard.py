"""Stage 2: persistence, dashboard reopen, exports. Data is SIMULATED."""
import csv
import io
import os
from pathlib import Path

import pytest

import storage
from collector import Console, replay_csv
from detector import DetectorSettings

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "demo.csv"


def _replay(db, path=FIXTURE, label="SIMULATED", markers=True):
    st = storage.Store(db)
    run_id, _ = replay_csv(path, store=st, settings=DetectorSettings(), paced=False, label=label,
                           markers_path=ROOT / "fixtures" / "demo_markers.csv" if markers else None,
                           keys=False, console=Console(verbose=False, stream=io.StringIO()))
    st.close()
    return run_id


@pytest.fixture
def two_runs(tmp_path):
    db = tmp_path / "s.db"
    other = tmp_path / "other.csv"
    other.write_text("elapsed_s,pressure_kpa\n" + "".join(f"{t},20.0\n" for t in range(40)) + "x,1\n")
    a = _replay(db)
    b = _replay(db, other, label="RECORDED", markers=False)
    return db, a, b


def test_each_launch_gets_fresh_run_id_and_metadata(two_runs):
    db, a, b = two_runs
    conn = storage.connect_readonly(db)
    runs = storage.list_runs(conn)
    assert a != b and set(runs["run_id"]) == {a, b}
    ra = storage.get_run(conn, a)
    assert ra["source_label"] == "SIMULATED" and ra["units"] == "kPa"
    assert ra["pressure_ref"] == "unconfirmed" and ra["status"] == "COMPLETE"
    assert '"alert_threshold_kpa": 2.0' in ra["settings_json"]
    rd = storage.readings(conn, a)
    assert len(rd) == 70 and rd["sample_index"].is_unique
    assert rd["smoothed_kpa"].notna().sum() == 70 - 34   # smoothing from t=34
    assert {"elapsed_s", "arrival_utc"} <= set(rd.columns)
    ev = storage.events(conn, a)
    assert list(ev[ev.kind.isin(["ALERT", "RECOVERY"])]["elapsed_s"]) == [54.0, 64.0]


def test_dashboard_connection_is_read_only(two_runs):
    db, a, _ = two_runs
    conn = storage.connect_readonly(db)
    with pytest.raises(Exception):
        conn.execute("DELETE FROM readings")


def test_exports_contain_only_selected_run(two_runs):
    db, a, b = two_runs
    conn = storage.connect_readonly(db)
    for run_id, n_read, label in ((a, 70, "SIMULATED"), (b, 40, "RECORDED")):
        rows = list(csv.DictReader(io.StringIO(storage.export_readings_csv(conn, run_id))))
        assert len(rows) == n_read
        assert {r["run_id"] for r in rows} == {run_id}
        assert {r["source_label"] for r in rows} == {label}
        evs = list(csv.DictReader(io.StringIO(storage.export_events_csv(conn, run_id))))
        assert {r["run_id"] for r in evs} == {run_id}
    evs_a = list(csv.DictReader(io.StringIO(storage.export_events_csv(conn, a))))
    types = {r["record_type"] for r in evs_a}
    assert types == {"detector_event", "operator_marker"}
    evs_b = list(csv.DictReader(io.StringIO(storage.export_events_csv(conn, b))))
    assert any(r["record_type"] == "input_rejected" for r in evs_b)


def test_detection_delay_uses_common_elapsed_scale(two_runs):
    db, a, _ = two_runs
    conn = storage.connect_readonly(db)
    d = storage.detection_delays(storage.events(conn, a), storage.markers(conn, a))
    assert [(x["marker"], x["delay_s"]) for x in d] == [("RESTRICTION", 4.0), ("RESTORATION", 4.0)]


def _app(db):
    from streamlit.testing.v1 import AppTest
    os.environ["STP_SENTINEL_DB"] = str(db)
    return AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=60)


def test_dashboard_empty_state(tmp_path):
    at = _app(tmp_path / "none.db").run()
    assert not at.exception
    assert any("No runs yet" in i.value for i in at.info)


def test_reopening_dashboard_preserves_history_without_duplicates(two_runs):
    db, a, b = two_runs
    raw = storage.Store(db)
    before = raw.conn.execute("SELECT COUNT(*), SUM(elapsed_s) FROM readings").fetchone()
    raw.close()
    for _ in range(3):                       # open, refresh, reopen
        at = _app(db).run()
        assert not at.exception
        at.run()                             # a rerun = browser refresh
        assert not at.exception
    raw = storage.Store(db)
    after = raw.conn.execute("SELECT COUNT(*), SUM(elapsed_s) FROM readings").fetchone()
    assert before == after == (110, sum(range(70)) + sum(range(40)))
    raw.close()


def test_dashboard_shows_selected_run_details(two_runs):
    db, a, b = two_runs
    at = _app(db).run()
    labels = {m.label: m.value for m in at.metric}
    assert labels["Run status"] == "COMPLETE"       # newest run (b) followed by default
    at.toggle[0].set_value(False).run()             # stop following, pick run a
    at.selectbox[0].set_value(a).run()
    assert not at.exception
    labels = {m.label: m.value for m in at.metric}
    assert labels["Baseline"] == "12.00 kPa"
    assert any("Last recovery at 64.0 s" in i.value for i in at.info)
    assert any("Replay complete" in i.value for i in at.info)


def test_stopped_live_feed_is_visibly_stale(tmp_path):
    db = tmp_path / "live.db"
    st = storage.Store(db)
    rid = st.create_run(source_label="LIVE", input_kind="serial", source_detail="COM9 @ 115200 baud",
                        settings=DetectorSettings().to_dict())
    # Simulate a collector that wrote a sample 60 s ago and then died (no finish_run).
    st.conn.execute("UPDATE runs SET last_arrival_utc='2020-01-01T00:00:00+00:00',"
                    " heartbeat_utc='2020-01-01T00:00:00+00:00', freshness='FRESH' WHERE run_id=?", (rid,))
    st.conn.commit()
    st.close()
    at = _app(db).run()
    assert not at.exception
    assert any("DATA STALE" in e.value for e in at.error)
    assert {m.label: m.value for m in at.metric}["Data"] == "STALE"


def test_replay_export_round_trips_as_recorded_run(two_runs, tmp_path):
    db, a, _ = two_runs
    conn = storage.connect_readonly(db)
    f = tmp_path / "replay.csv"
    f.write_text(storage.export_replay_csv(conn, a))
    rid = _replay(db, f, label="RECORDED", markers=False)
    conn = storage.connect_readonly(db)
    ev = storage.events(conn, rid)
    assert list(ev[ev.kind.isin(["ALERT", "RECOVERY"])]["elapsed_s"]) == [54.0, 64.0]
    assert storage.get_run(conn, rid)["source_label"] == "RECORDED"
