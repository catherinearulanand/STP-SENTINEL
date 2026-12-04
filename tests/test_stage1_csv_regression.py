"""Stage 1 regression: the deterministic demo fixture (SIMULATED)."""
from pathlib import Path

from collector import Console, replay_csv
from detector import Detector, DetectorSettings
from fixtures.make_demo_fixture import demo_rows
from inputs import CsvRow, read_csv
from storage import Store

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "demo.csv"
EXPECTED = [("CALIBRATED", 29.0), ("ALERT", 54.0), ("RECOVERY", 64.0)]


def test_fixture_file_matches_specification():
    rows = [r for r in read_csv(FIXTURE)]
    assert all(isinstance(r, CsvRow) for r in rows)
    got = [(r.elapsed_s, r.pressure_kpa) for r in rows]
    assert got == [(float(t), p) for t, p in demo_rows()]
    assert len(got) == 70
    spec = {**{t: 12.0 for t in range(0, 40)}, 40: 17.0, **{t: 12.0 for t in range(41, 50)},
            **{t: 15.0 for t in range(50, 60)}, **{t: 12.0 for t in range(60, 70)}}
    assert dict(got) == {float(k): v for k, v in spec.items()}


def test_detector_alone_gives_exact_outcomes():
    det = Detector(DetectorSettings())
    events = []
    for r in read_csv(FIXTURE):
        events += det.process(r.elapsed_s, r.pressure_kpa).events
    assert [(e.kind, e.elapsed_s) for e in events] == EXPECTED
    assert det.baseline == 12.0


def test_isolated_spike_at_40_causes_no_alert():
    det = Detector()
    for r in read_csv(FIXTURE):
        res = det.process(r.elapsed_s, r.pressure_kpa)
        if r.elapsed_s <= 49:
            assert res.state != "ALERT"
            assert res.alert_pending == 0


def test_terminal_replay_end_to_end(tmp_path):
    store = Store(tmp_path / "t.db")
    run_id, sess = replay_csv(FIXTURE, store=store, settings=DetectorSettings(), paced=False,
                              markers_path=ROOT / "fixtures" / "demo_markers.csv", keys=False,
                              console=Console(verbose=False, stream=open(tmp_path / "out.txt", "w")))
    got = [(e.kind, e.elapsed_s) for e in sess.all_events if e.kind in ("CALIBRATED", "ALERT", "RECOVERY")]
    assert got == EXPECTED
    assert sess.counts.accepted == 70 and sess.counts.rejected == 0
    row = store.conn.execute("SELECT status, source_label, baseline_kpa FROM runs WHERE run_id=?", (run_id,)).fetchone()
    assert row == ("COMPLETE", "SIMULATED", 12.0)
    summary = sess.summary("COMPLETE")
    assert "RESTRICTION at 50.0 s -> ALERT delay 4.0 s" in summary
    assert "RESTORATION at 60.0 s -> RECOVERY delay 4.0 s" in summary


def test_paced_playback_uses_file_time(tmp_path):
    """Paced mode at high speed must give identical detector outcomes."""
    store = Store(tmp_path / "t.db")
    _, sess = replay_csv(FIXTURE, store=store, settings=DetectorSettings(), paced=True, speed=200,
                         keys=False, console=Console(verbose=False, stream=open(tmp_path / "o", "w")))
    got = [(e.kind, e.elapsed_s) for e in sess.all_events if e.kind in ("CALIBRATED", "ALERT", "RECOVERY")]
    assert got == EXPECTED
