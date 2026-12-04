"""Stage 3: ESP32 serial adapter tested with SYNTHETIC serial messages.
No physical board is involved in any of these tests."""
import io
import json
import os
import sys
import threading
import time

import pytest

import storage
from collector import Console, run_serial
from detector import DetectorSettings
from inputs import (DUPLICATE, INTERRUPT, OK, LineBuffer, Packet, Rejected, SequenceTracker,
                    SerialClock, parse_line)


def pkt(seq, p=12.0, up=None, dev="stp-01"):
    up = seq * 1000 if up is None else up
    return json.dumps({"v": 1, "device_id": dev, "seq": seq, "uptime_ms": up, "pressure_kpa": p})


# ------------------------------------------------------------------ parsing
def test_parses_contract_example():
    r = parse_line(b'{"v":1,"device_id":"stp-01","seq":42,"uptime_ms":42000,"pressure_kpa":12.4}\r\n')
    assert isinstance(r, Packet)
    assert (r.device_id, r.seq, r.uptime_ms, r.pressure_kpa) == ("stp-01", 42, 42000, 12.4)


def test_zero_and_negative_pressure_are_valid():
    assert parse_line(pkt(1, 0)).pressure_kpa == 0.0
    assert parse_line(pkt(1, 0.0)).pressure_kpa == 0.0
    assert parse_line(pkt(1, -3.5)).pressure_kpa == -3.5


@pytest.mark.parametrize("line,why", [
    (b"ets Jun  8 2016 00:22:57", "malformed JSON"),
    (b'{"v":1,"device_id":"stp-01","seq":1,', "malformed JSON"),
    (b"[1,2,3]", "not an object"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1}', "missing pressure"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":null}', "missing pressure"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":"12.4"}', "not a number"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":true}', "not a number"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":NaN}', "not finite"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":Infinity}', "not finite"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":-Infinity}', "not finite"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":1e999}', "not finite"),
    (b'{"v":2,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":1}', "unsupported protocol"),
    (b'{"v":1,"seq":1,"uptime_ms":1,"pressure_kpa":1}', "device_id"),
    (b'{"v":1,"device_id":"stp-01","uptime_ms":1,"pressure_kpa":1}', "seq"),
    (b'{"v":1,"device_id":"stp-01","seq":-1,"uptime_ms":1,"pressure_kpa":1}', "seq"),
    (b'{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1.5,"pressure_kpa":1}', "uptime_ms"),
    (b"\xff\xfe\x00garbage", "UTF-8"),
    (b"", "empty"),
    (b"{" + b"x" * 2000 + b"}", "longer than"),
])
def test_rejects_bad_lines_with_reason(line, why):
    r = parse_line(line)
    assert isinstance(r, Rejected), line
    assert why in r.reason


def test_line_buffer_handles_partial_reads():
    b = LineBuffer()
    assert b.feed(b'{"v":1,') == []
    assert b.feed(b'"x":2}\r\n{"a"') == [b'{"v":1,"x":2}']
    assert b.feed(b":1}\n") == [b'{"a":1}']


# --------------------------------------------------------------- sequencing
def test_sequence_tracker():
    t = SequenceTracker()
    assert t.check(parse_line(pkt(1)))[0] == OK
    assert t.check(parse_line(pkt(2)))[0] == OK
    assert t.check(parse_line(pkt(2)))[0] == DUPLICATE          # exact repeat
    assert t.check(parse_line(pkt(1)))[0] == DUPLICATE          # late repeat of older packet
    v, why = t.check(parse_line(pkt(5)))
    assert v == INTERRUPT and "Skipped 2 packet(s)" in why
    v, why = t.check(parse_line(pkt(0, up=300)))
    assert v == INTERRUPT and "restart" in why.lower()
    assert t.check(parse_line(pkt(1, up=1300)))[0] == OK
    v, why = t.check(parse_line(pkt(2, up=2300, dev="stp-02")))
    assert v == INTERRUPT and "Device changed" in why


def test_serial_clock_follows_device_time_and_never_goes_back():
    c = SerialClock()
    assert c.elapsed(5000, 0.3) == 0.3
    assert c.elapsed(6000, 1.9) == pytest.approx(1.3)            # host jitter ignored
    c.new_segment()                                              # restart: uptime back to 0
    t = c.elapsed(0, 0.5)                                        # host clock odd; still forward
    assert t > 1.3


# ----------------------------------------------------- end-to-end collector
class FakePort:
    """Synthetic serial port. Each script is a list of byte chunks; the special
    chunk 'DISCONNECT' raises like an unplugged USB cable."""

    def __init__(self, chunks, timeout):
        self.chunks, self.timeout = list(chunks), timeout

    @property
    def in_waiting(self):
        return 0

    def read(self, n=1):
        if not self.chunks:
            time.sleep(min(self.timeout, 0.02))
            return b""
        c = self.chunks.pop(0)
        if c == "DISCONNECT":
            import serial
            raise serial.SerialException("device reports readiness to read but returned no data")
        return c

    def close(self):
        pass


def opener_for(*sessions):
    sessions = list(sessions)

    def opener(port, baud, timeout):
        if not sessions:
            raise OSError("could not open port: FileNotFoundError")
        return FakePort(sessions.pop(0), timeout)
    return opener


def lines(*items):
    return [(x if isinstance(x, bytes) else x.encode()) + b"\n" for x in items]


def run(tmp_path, opener, seconds=1.0, settings=None):
    st = storage.Store(tmp_path / "live.db")
    run_id, sess = run_serial("FAKE", 115200, store=st, settings=settings or DetectorSettings(),
                              keys=False, console=Console(verbose=False, stream=io.StringIO()),
                              max_seconds=seconds, opener=opener, read_timeout=0.02,
                              reconnect_every=0.05)
    return st, run_id, sess


def evk(sess, *only):
    return [(e.kind, round(e.elapsed_s, 3)) for e in sess.all_events if not only or e.kind in only]


def test_live_fixture_shape_gives_same_outcomes_as_csv(tmp_path):
    """Same profile as fixtures/demo.csv, sent as serial JSON: switching input changes nothing."""
    prof = [17.0 if t == 40 else 15.0 if 50 <= t <= 59 else 12.0 for t in range(70)]
    chunks = lines(*[pkt(t, p, up=10000 + t * 1000) for t, p in enumerate(prof)])
    st, rid, sess = run(tmp_path, opener_for(chunks))
    base = sess.all_events[0].elapsed_s - 29  # segment origin (host time at first packet)
    got = [(k, round(t - base, 3)) for k, t in evk(sess, "CALIBRATED", "ALERT", "RECOVERY")]
    assert got == [("CALIBRATED", 29.0), ("ALERT", 54.0), ("RECOVERY", 64.0)]
    row = st.conn.execute("SELECT source_label, accepted, device_id FROM runs WHERE run_id=?", (rid,)).fetchone()
    assert row == ("LIVE", 70, "stp-01")


def test_malformed_and_duplicates_counted_and_ignored(tmp_path):
    p1 = (pkt(1) + "\n").encode()
    chunks = (lines(b"ets Jun  8 2016 boot noise", pkt(0))
              + [p1[:20], p1[20:]]                    # one packet split across two reads
              + lines(pkt(1), pkt(2),                 # exact duplicate of seq 1
                      '{"v":1,"device_id":"stp-01","seq":3,"uptime_ms":3000}', pkt(3, 0.0),
                      '{"v":1,"device_id":"stp-01","seq":4,"uptime_ms":4000,"pressure_kpa":NaN}'))
    st, rid, sess = run(tmp_path, opener_for(chunks), seconds=0.5)
    c = sess.counts
    assert c.accepted == 4                            # seq 0,1,2,3 (3 has pressure 0.0)
    assert c.duplicates == 1
    assert c.rejected == 3                            # boot noise, missing pressure, NaN
    r = st.conn.execute("SELECT accepted, rejected, duplicates FROM runs WHERE run_id=?", (rid,)).fetchone()
    assert r == (4, 3, 1)
    reasons = [x[0] for x in st.conn.execute("SELECT reason FROM rejects WHERE run_id=?", (rid,))]
    assert any("missing pressure" in x for x in reasons) and any("finite" in x for x in reasons)
    zero = st.conn.execute("SELECT pressure_kpa FROM readings WHERE run_id=? AND seq=3", (rid,)).fetchone()
    assert zero == (0.0,)


def test_gap_restart_and_reconnect_interrupt_evidence(tmp_path):
    s1 = lines(*[pkt(i) for i in range(0, 10)], pkt(13),           # skip 10-12
               *[pkt(i, up=500 + i * 1000) for i in range(0, 3)])  # restart: seq 0, low uptime
    s1.append("DISCONNECT")
    s2 = lines(*[pkt(i, up=50000 + i * 1000) for i in range(3, 6)])
    st, rid, sess = run(tmp_path, opener_for(s1, s2), seconds=1.0)
    causes = [e.details["cause"] for e in sess.all_events if e.kind == "INTERRUPTION"]
    assert any("Skipped 3 packet(s)" in c for c in causes)
    assert any("restart" in c.lower() for c in causes)
    assert any("reconnected" in c for c in causes)
    restarted = [e for e in sess.all_events if e.kind == "CALIBRATION_RESTARTED"]
    assert len(restarted) >= 3            # calibration never completes across interruptions
    assert sess.det.baseline is None


def test_interruption_during_open_alert_cannot_recover(tmp_path):
    # 30 calibration + 7 high opens alert; 4 normal gives clear 2/3; then a skip,
    # then 6 normal: window refills, only clear 2/3 again -> still ALERT.
    seqs = list(range(0, 30)) + list(range(30, 37)) + list(range(37, 41)) + list(range(45, 51))
    prs = [12.0] * 30 + [15.0] * 7 + [12.0] * 4 + [12.0] * 6
    chunks = lines(*[pkt(s, p) for s, p in zip(seqs, prs)])
    st, rid, sess = run(tmp_path, opener_for(chunks), seconds=0.6)
    k = [x for x, _ in evk(sess)]
    assert "ALERT" in k and "INTERRUPTION" in k and "RECOVERY" not in k
    assert sess.det.state == "ALERT" and sess.det.clear_pending == 2
    # one more fresh normal packet now completes recovery
    chunks = lines(*[pkt(s, p) for s, p in zip(seqs + [51], prs + [12.0])])
    st2, _, sess2 = run(tmp_path / "second", opener_for(chunks), seconds=0.6)
    assert [x for x, _ in evk(sess2, "RECOVERY")] == ["RECOVERY"]


def test_silence_marks_data_stale_and_keeps_alert(tmp_path):
    chunks = lines(*[pkt(s, 12.0 if s < 30 else 9.0) for s in range(0, 37)])  # downward alert
    st, rid, sess = run(tmp_path, opener_for(chunks), seconds=4.0)  # then >3 s silence
    k = [x for x, _ in evk(sess)]
    assert k.index("ALERT") < k.index("DATA_STALE")
    assert "below baseline" in next(e.reason for e in sess.all_events if e.kind == "ALERT")
    assert sess.det.state == "ALERT"
    row = st.conn.execute("SELECT freshness, status, detector_state FROM runs WHERE run_id=?", (rid,)).fetchone()
    assert row == ("STALE", "STOPPED", "ALERT")


def test_missing_port_keeps_retrying_and_goes_stale(tmp_path):
    st, rid, sess = run(tmp_path, opener_for(), seconds=3.5)
    assert [x for x, _ in evk(sess, "DATA_STALE")] == ["DATA_STALE"]


@pytest.mark.skipif(os.name == "nt" or sys.platform == "darwin", reason="uses a Linux pseudo-terminal")
def test_real_pyserial_over_pseudo_terminal(tmp_path):
    """Opens a real OS serial device (a pty) through pyserial: closest to a board without one."""
    import pty
    master, slave = pty.openpty()
    name = os.ttyname(slave)

    def writer():
        time.sleep(0.3)
        for t in range(40):
            p = 12.0 if t < 32 else 16.0
            os.write(master, (pkt(t, p) + "\n").encode())
            time.sleep(0.005)
    threading.Thread(target=writer, daemon=True).start()
    st = storage.Store(tmp_path / "pty.db")
    rid, sess = run_serial(name, 115200, store=st, settings=DetectorSettings(), keys=False,
                           console=Console(verbose=False, stream=io.StringIO()), max_seconds=1.5)
    assert sess.counts.accepted == 40
    assert [e.kind for e in sess.all_events if e.kind in ("CALIBRATED", "ALERT")] == ["CALIBRATED", "ALERT"]
