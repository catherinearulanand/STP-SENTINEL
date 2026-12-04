"""STP Sentinel collector.

Owns input, validation, detector state and database writes. Run it in its own
terminal; the dashboard only reads what this program stores, so closing or
refreshing the browser never stops collection.

  python collector.py csv fixtures/demo.csv                 paced demo (1 sample per second)
  python collector.py csv fixtures/demo.csv --fast          instant replay (tests)
  python collector.py ports                                 list COM ports
  python collector.py serial --port COM5                    live ESP32 over USB

While running, type  r  then Enter to record "restriction applied" and
n  then Enter to record "normal flow restored" (operator markers).
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from detector import ALERT, STALE, Detector, DetectorSettings
from inputs import (DUPLICATE, INTERRUPT, CsvFormatError, CsvRow, LineBuffer, Packet,
                    Rejected, SequenceTracker, SerialClock, parse_line, read_csv)
from storage import DEFAULT_DB, Store, utc_now

HERE = Path(__file__).resolve().parent
MARKER_KEYS = {"r": "RESTRICTION", "n": "RESTORATION"}


# ------------------------------------------------------------------ console
class Console:
    def __init__(self, verbose: bool = True, stream=None):
        self.verbose = verbose
        self.stream = stream or sys.stdout

    def line(self, text: str) -> None:
        print(text, file=self.stream, flush=True)


# ---------------------------------------------------------------- session
@dataclass
class Counts:
    accepted: int = 0
    rejected: int = 0
    duplicates: int = 0
    interruptions: int = 0


class Session:
    """Glue between one detector, the database and the terminal."""

    def __init__(self, store: Store, run_id: str, detector: Detector, console: Console):
        self.store, self.run_id, self.det, self.con = store, run_id, detector, console
        self.idx = 0
        self.counts = Counts()
        self.all_events = []
        self.reject_reasons: dict[str, int] = {}
        self.marker_log: list[tuple[str, float]] = []

    def _emit(self, events, arrival=None) -> None:
        if not events:
            return
        self.store.add_events(self.run_id, events, arrival, self.det.state, self.det.freshness)
        for e in events:
            self.all_events.append(e)
            if e.kind == "INTERRUPTION":
                self.counts.interruptions += 1
            tag = {"ALERT": "*** ALERT ***", "RECOVERY": "*** RECOVERY ***"}.get(e.kind, f"[{e.kind}]")
            self.con.line(f"  t={e.elapsed_s:7.1f} s  {tag} {e.reason}")

    def tick(self, now_elapsed: float) -> None:
        self._emit(self.det.tick(now_elapsed))

    def interrupt(self, reason: str, elapsed: float) -> None:
        self._emit(self.det.interrupt(reason, elapsed))

    def sample(self, elapsed: float, pressure: float, *, device_id=None, seq=None, uptime_ms=None):
        arrival = utc_now()
        res = self.det.process(elapsed, pressure)
        self.store.add_reading(self.run_id, self.idx, res, arrival, baseline=self.det.baseline,
                               device_id=device_id, seq=seq, uptime_ms=uptime_ms)
        self.idx += 1
        self.counts.accepted += 1
        if self.con.verbose:
            sm = f"{res.smoothed_kpa:6.2f}" if res.smoothed_kpa is not None else "   -  "
            dv = f"{res.deviation_kpa:+6.2f}" if res.deviation_kpa is not None else "   -  "
            extra = ""
            if res.state == ALERT:
                extra = f" (clear {res.clear_pending}/{self.det.s.clear_count})"
            elif res.alert_pending:
                extra = f" (alert {res.alert_pending}/{self.det.s.alert_count})"
            self.con.line(f"t={elapsed:7.1f} s  raw {pressure:6.2f}  smooth {sm}  dev {dv}  "
                          f"{res.state}{extra}")
        self._emit(res.events, arrival)
        return res

    def reject(self, reason: str, raw: str | None, elapsed: float | None = None,
               category: str = "rejected") -> None:
        self.store.add_reject(self.run_id, category, reason, raw, elapsed)
        if category == "duplicate":
            self.counts.duplicates += 1
        else:
            self.counts.rejected += 1
        key = reason.split(": ", 1)[-1] if reason.startswith("line ") else reason
        self.reject_reasons[key] = self.reject_reasons.get(key, 0) + 1
        self.con.line(f"  [{category.upper()}] {reason}")

    def marker(self, kind: str, elapsed: float, note: str | None, origin: str) -> None:
        self.store.add_marker(self.run_id, kind, elapsed, note, origin)
        self.marker_log.append((kind, elapsed))
        self.con.line(f"  t={elapsed:7.1f} s  [OPERATOR] {kind} recorded ({origin})"
                      + (f": {note}" if note else ""))

    def summary(self, status: str) -> str:
        c = self.counts
        lines = ["", "=" * 70, f"Run {self.run_id}  status {status}",
                 f"Accepted {c.accepted}, rejected {c.rejected}, duplicates ignored {c.duplicates}, "
                 f"interruptions {c.interruptions}"]
        if self.det.baseline is not None:
            lines.append(f"Baseline {self.det.baseline:.2f} kPa")
        for reason, n in sorted(self.reject_reasons.items()):
            lines.append(f"  {n} x {reason}")
        key = [e for e in self.all_events if e.kind in ("ALERT", "RECOVERY")]
        lines.append(f"Alerts {sum(e.kind == 'ALERT' for e in key)}, recoveries "
                     f"{sum(e.kind == 'RECOVERY' for e in key)}")
        for e in key:
            lines.append(f"  {e.kind:8s} at {e.elapsed_s:.1f} s: {e.reason}")
        for kind, t in self.marker_log:
            target = "ALERT" if kind == "RESTRICTION" else "RECOVERY"
            hit = next((e for e in key if e.kind == target and e.elapsed_s >= t), None)
            delay = f"{hit.elapsed_s - t:.1f} s" if hit else "no matching event"
            lines.append(f"  Operator {kind} at {t:.1f} s -> {target} delay {delay}")
        if self.det.state == ALERT:
            lines.append("NOTE: an alert was still open when the run ended.")
        lines.append("=" * 70)
        text = "\n".join(lines)
        self.con.line(text)
        return text


# --------------------------------------------------------------- keyboard
class KeyPoller:
    """Non-blocking 'r' / 'n' operator keys. Windows: single key press.
    Mac/Linux: type the letter then Enter."""

    def __init__(self, enabled: bool):
        self.enabled = enabled and sys.stdin is not None and sys.stdin.isatty()
        self._win = os.name == "nt"

    def poll(self) -> list[str]:
        if not self.enabled:
            return []
        keys = []
        try:
            if self._win:
                import msvcrt
                while msvcrt.kbhit():
                    keys.append(msvcrt.getwch().lower())
            else:
                import select
                while select.select([sys.stdin], [], [], 0)[0]:
                    line = sys.stdin.readline()
                    if not line:
                        self.enabled = False
                        break
                    keys.extend(line.strip().lower())
        except Exception:
            self.enabled = False
        return [MARKER_KEYS[k] for k in keys if k in MARKER_KEYS]


def load_markers(path: str | Path) -> list[tuple[float, str, str]]:
    """Operator marker file: elapsed_s,kind,note  (kind RESTRICTION or RESTORATION)."""
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            kind = row["kind"].strip().upper()
            if kind not in ("RESTRICTION", "RESTORATION"):
                raise ValueError(f"marker kind must be RESTRICTION or RESTORATION, got {kind}")
            out.append((float(row["elapsed_s"]), kind, (row.get("note") or "").strip()))
    return sorted(out)


# ------------------------------------------------------------------- CSV
def replay_csv(path, *, store: Store, settings: DetectorSettings, label: str = "SIMULATED",
               paced: bool = True, speed: float = 1.0, markers_path=None, keys: bool = True,
               console: Console | None = None, pressure_ref: str = "unconfirmed",
               note: str | None = None) -> tuple[str, Session]:
    console = console or Console()
    rows = list(read_csv(path))  # validates the header before a run is created
    marks = load_markers(markers_path) if markers_path else []
    run_id = store.create_run(source_label=label, input_kind="csv",
                              source_detail=str(Path(path)), settings=settings.to_dict(),
                              pressure_ref=pressure_ref, note=note)
    det = Detector(settings)
    sess = Session(store, run_id, det, console)
    poller = KeyPoller(keys and paced)
    mode = f"paced x{speed:g}" if paced else "fast"
    console.line(f"Run {run_id}  [{label}]  CSV {path}  ({mode}, {len(rows)} lines)")
    if poller.enabled:
        console.line("Operator keys: r = restriction applied, n = normal flow restored")

    def release_markers(upto: float) -> None:
        while marks and marks[0][0] <= upto:
            t, kind, n = marks.pop(0)
            sess.marker(kind, t, n or None, "file")

    status = "COMPLETE"
    start = time.monotonic()
    last_hb = 0.0
    try:
        for item in rows:
            t = item.elapsed_s
            if paced and t is not None:
                while True:
                    now_file = (time.monotonic() - start) * speed
                    if now_file >= t:
                        break
                    sess.tick(now_file)
                    release_markers(now_file)
                    for kind in poller.poll():
                        sess.marker(kind, now_file, None, "keyboard")
                    if time.monotonic() - last_hb >= 1.0:
                        store.heartbeat(run_id, det.freshness)
                        last_hb = time.monotonic()
                    time.sleep(min(0.1, max(0.0, (t - now_file) / speed)))
            if t is not None:
                release_markers(t)
                sess.tick(t)  # honours gaps in file time
            if isinstance(item, CsvRow):
                sess.sample(item.elapsed_s, item.pressure_kpa)
            else:
                sess.reject(item.reason, item.raw, item.elapsed_s)
        release_markers(float("inf"))
        sess._emit([_note_event("RUN_COMPLETE", det, "End of file reached; run complete.")])
    except KeyboardInterrupt:
        status = "STOPPED"
        sess._emit([_note_event("RUN_STOPPED", det, "Replay stopped by operator (Ctrl+C).")])
    store.finish_run(run_id, status)
    sess.summary(status)
    return run_id, sess


def _note_event(kind, det, reason):
    from detector import Event
    t = det.last_valid_elapsed if det.last_valid_elapsed is not None else 0.0
    return Event(kind, t, reason)


# ---------------------------------------------------------------- serial
def open_serial(port: str, baud: int, timeout: float):
    import serial
    return serial.serial_for_url(port, baudrate=baud, timeout=timeout)


def run_serial(port: str, baud: int, *, store: Store, settings: DetectorSettings,
               keys: bool = True, console: Console | None = None, max_seconds: float | None = None,
               pressure_ref: str = "unconfirmed", note: str | None = None,
               opener=open_serial, read_timeout: float = 0.2,
               reconnect_every: float = 2.0) -> tuple[str, Session]:
    import serial  # noqa: F401  (fail early with a clear message if pyserial is missing)

    console = console or Console()
    run_id = store.create_run(source_label="LIVE", input_kind="serial",
                              source_detail=f"{port} @ {baud} baud", settings=settings.to_dict(),
                              pressure_ref=pressure_ref, note=note)
    det = Detector(settings)
    sess = Session(store, run_id, det, console)
    poller = KeyPoller(keys)
    tracker, clock, buf = SequenceTracker(), SerialClock(), LineBuffer()
    console.line(f"Run {run_id}  [LIVE]  serial {port} @ {baud} baud. Ctrl+C to stop.")
    if poller.enabled:
        console.line("Operator keys: r = restriction applied, n = normal flow restored")

    t0 = time.monotonic()
    last_sample_mono = None
    ser = None
    ever_connected = False
    reconnected = False
    next_try = 0.0
    last_hb = 0.0
    status = "STOPPED"

    def now_elapsed() -> float:
        m = time.monotonic()
        if clock.last is None or last_sample_mono is None:
            return m - t0
        return clock.last + (m - last_sample_mono)

    try:
        while True:
            mono = time.monotonic()
            if max_seconds is not None and mono - t0 >= max_seconds:
                break
            if ser is None:
                if mono >= next_try:
                    try:
                        ser = opener(port, baud, read_timeout)
                        console.line(f"  Connected to {port}.")
                        if ever_connected:
                            reconnected = True
                        ever_connected = True
                    except Exception as e:  # SerialException, OSError, FileNotFoundError
                        if not ever_connected and next_try == 0.0:
                            console.line(f"  Cannot open {port}: {e}. Retrying every {reconnect_every:g} s...")
                        next_try = mono + reconnect_every
                if ser is None:
                    time.sleep(read_timeout)
            else:
                try:
                    data = ser.read(max(1, getattr(ser, "in_waiting", 0) or 0))
                except Exception as e:
                    console.line(f"  Serial connection lost: {e}. Will reconnect.")
                    try:
                        ser.close()
                    except Exception:
                        pass
                    ser = None
                    buf.clear()
                    tracker.reset()
                    clock.new_segment()
                    next_try = time.monotonic() + reconnect_every
                    data = b""
                for line in buf.feed(data):
                    result = parse_line(line)
                    if isinstance(result, Rejected):
                        sess.reject(result.reason, result.raw)
                        continue
                    pkt: Packet = result
                    verdict, why = tracker.check(pkt)
                    if verdict == DUPLICATE:
                        sess.reject(why, pkt.raw, category="duplicate")
                        continue
                    host_el = time.monotonic() - t0
                    if verdict == INTERRUPT or reconnected:
                        clock.new_segment()
                    t = clock.elapsed(pkt.uptime_ms, host_el)
                    if reconnected:
                        sess.interrupt("Serial port reconnected", t)
                        reconnected = False
                    if verdict == INTERRUPT:
                        sess.interrupt(why, t)
                    sess.sample(t, pkt.pressure_kpa, device_id=pkt.device_id, seq=pkt.seq,
                                uptime_ms=pkt.uptime_ms)
                    last_sample_mono = time.monotonic()
            sess.tick(now_elapsed())
            for kind in poller.poll():
                sess.marker(kind, now_elapsed(), None, "keyboard")
            if time.monotonic() - last_hb >= 1.0:
                store.heartbeat(run_id, det.freshness)
                last_hb = time.monotonic()
    except KeyboardInterrupt:
        pass
    sess._emit([_note_event("RUN_STOPPED", det, "Live collection stopped by operator.")])
    if ser is not None:
        try:
            ser.close()
        except Exception:
            pass
    store.finish_run(run_id, status)
    sess.summary(status)
    return run_id, sess


def list_ports() -> None:
    from serial.tools import list_ports as lp
    ports = list(lp.comports())
    if not ports:
        print("No serial ports found. Plug in the ESP32 with a DATA USB cable and check Device Manager.")
    for p in ports:
        print(f"{p.device:10s} {p.description}")


# ------------------------------------------------------------------- CLI
def settings_from_args(a) -> DetectorSettings:
    return DetectorSettings(
        calibration_samples=a.calibration_samples, smoothing_window=a.smoothing_window,
        alert_threshold_kpa=a.alert_kpa, clear_threshold_kpa=a.clear_kpa,
        alert_count=a.alert_count, clear_count=a.clear_count,
        stale_after_s=a.stale_after, max_gap_s=a.max_gap)


def build_parser() -> argparse.ArgumentParser:
    d = DetectorSettings()
    p = argparse.ArgumentParser(description="STP Sentinel collector")
    sub = p.add_subparsers(dest="mode", required=True)

    def common(sp):
        sp.add_argument("--db", default=str(DEFAULT_DB), help="SQLite file (default data/stp_sentinel.db)")
        sp.add_argument("--quiet", action="store_true", help="print events only, not every sample")
        sp.add_argument("--no-keys", action="store_true", help="disable r/n operator keys")
        sp.add_argument("--pressure-ref", choices=["gauge", "absolute", "unconfirmed"], default="unconfirmed")
        sp.add_argument("--note", help="free-text note stored with the run")
        g = sp.add_argument_group("detector settings (simulation defaults)")
        g.add_argument("--calibration-samples", type=int, default=d.calibration_samples)
        g.add_argument("--smoothing-window", type=int, default=d.smoothing_window)
        g.add_argument("--alert-kpa", type=float, default=d.alert_threshold_kpa)
        g.add_argument("--clear-kpa", type=float, default=d.clear_threshold_kpa)
        g.add_argument("--alert-count", type=int, default=d.alert_count)
        g.add_argument("--clear-count", type=int, default=d.clear_count)
        g.add_argument("--stale-after", type=float, default=d.stale_after_s)
        g.add_argument("--max-gap", type=float, default=d.max_gap_s)

    c = sub.add_parser("csv", help="replay a CSV file (elapsed_s,pressure_kpa)")
    c.add_argument("path")
    c.add_argument("--fast", action="store_true", help="no waiting between samples (for tests)")
    c.add_argument("--speed", type=float, default=1.0, help="paced playback speed (2 = twice as fast)")
    c.add_argument("--label", choices=["SIMULATED", "RECORDED"], default="SIMULATED",
                   help="SIMULATED for generated data, RECORDED for data captured from real hardware")
    c.add_argument("--markers", help="operator marker CSV: elapsed_s,kind,note")
    common(c)

    s = sub.add_parser("serial", help="live ESP32 over USB (one JSON object per line)")
    s.add_argument("--port", required=True, help="e.g. COM5 on Windows, /dev/ttyUSB0 on Linux")
    s.add_argument("--baud", type=int, default=115200)
    common(s)

    sub.add_parser("ports", help="list available serial ports")
    return p


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    if a.mode == "ports":
        list_ports()
        return 0
    try:
        settings = settings_from_args(a)
        settings.validate()
    except ValueError as e:
        print(f"Invalid settings: {e}")
        return 2
    store = Store(a.db)
    console = Console(verbose=not a.quiet)
    try:
        if a.mode == "csv":
            if a.speed <= 0:
                print("--speed must be positive")
                return 2
            replay_csv(a.path, store=store, settings=settings, label=a.label, paced=not a.fast,
                       speed=a.speed, markers_path=a.markers, keys=not a.no_keys, console=console,
                       pressure_ref=a.pressure_ref, note=a.note)
        else:
            run_serial(a.port, a.baud, store=store, settings=settings, keys=not a.no_keys,
                       console=console, pressure_ref=a.pressure_ref, note=a.note)
    except CsvFormatError as e:
        print(f"CSV problem: {e}")
        return 2
    except ModuleNotFoundError as e:
        print(f"Missing package ({e.name}). Did you activate the venv and run pip install -r requirements.txt?")
        return 2
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
