"""Input adapters: CSV file rows and ESP32 serial JSON lines.

Both adapters only validate and describe input. They never make detection
decisions; the collector passes their output to the shared Detector.
"""

from __future__ import annotations

import csv
import json
import math
from collections import deque
from dataclasses import dataclass
from pathlib import Path

PROTOCOL_VERSION = 1
MAX_LINE_BYTES = 1024


@dataclass
class Rejected:
    reason: str
    raw: str
    elapsed_s: float | None = None


# ====================================================================== CSV
@dataclass
class CsvRow:
    line_no: int
    elapsed_s: float
    pressure_kpa: float


class CsvFormatError(Exception):
    pass


def _finite_float(text: str) -> float | None:
    try:
        v = float(text)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def read_csv(path: str | Path):
    """Yield CsvRow or Rejected for each data line.

    Contract: header elapsed_s,pressure_kpa; elapsed starts at 0 and strictly
    increases. Raises CsvFormatError for problems that make the whole file
    unusable (missing file, wrong header, first time not zero).
    """
    path = Path(path)
    if not path.exists():
        raise CsvFormatError(f"CSV file not found: {path}")
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if header is None or [h.strip().lower() for h in header[:2]] != ["elapsed_s", "pressure_kpa"]:
            raise CsvFormatError(f"{path.name}: first line must be 'elapsed_s,pressure_kpa', got {header}")
        last_t: float | None = None
        for line_no, row in enumerate(reader, start=2):
            raw = ",".join(row)
            if not row or all(not c.strip() for c in row):
                continue  # blank line
            t = _finite_float(row[0].strip()) if row else None
            if t is None:
                yield Rejected(f"line {line_no}: elapsed_s missing or not a finite number", raw)
                continue
            if last_t is None and t != 0:
                raise CsvFormatError(f"{path.name}: elapsed_s must start at 0 (line {line_no} has {row[0]})")
            if last_t is not None and t <= last_t:
                yield Rejected(f"line {line_no}: elapsed_s {t:g} does not increase (previous {last_t:g})", raw, t)
                continue
            last_t = t
            ptxt = row[1].strip() if len(row) > 1 else ""
            if ptxt == "":
                yield Rejected(f"line {line_no}: missing pressure", raw, t)
                continue
            try:
                p = float(ptxt)
            except ValueError:
                yield Rejected(f"line {line_no}: pressure '{ptxt}' is not a number", raw, t)
                continue
            if not math.isfinite(p):
                yield Rejected(f"line {line_no}: pressure '{ptxt}' is not finite", raw, t)
                continue
            yield CsvRow(line_no, t, p)


# =================================================================== serial
@dataclass
class Packet:
    device_id: str
    seq: int
    uptime_ms: int
    pressure_kpa: float
    raw: str


def _reject_constant(name):  # json accepts NaN/Infinity unless told otherwise
    raise ValueError(f"non-finite value {name}")


def parse_line(line: bytes | str) -> Packet | Rejected:
    """Parse one serial line: a UTF-8 JSON object such as
    {"v":1,"device_id":"stp-01","seq":42,"uptime_ms":42000,"pressure_kpa":12.4}"""
    if isinstance(line, bytes):
        if len(line) > MAX_LINE_BYTES:
            return Rejected(f"line longer than {MAX_LINE_BYTES} bytes", repr(line[:80]))
        try:
            text = line.decode("utf-8")
        except UnicodeDecodeError:
            return Rejected("not valid UTF-8 (wrong baud rate or boot noise?)", repr(line[:80]))
    else:
        text = line
    text = text.strip()
    if not text:
        return Rejected("empty line", "")
    try:
        obj = json.loads(text, parse_constant=_reject_constant)
    except ValueError as e:
        if "non-finite" in str(e):
            return Rejected("pressure or field is not finite (NaN/Infinity)", text)
        return Rejected("malformed JSON", text)
    if not isinstance(obj, dict):
        return Rejected("JSON is not an object", text)
    if obj.get("v") != PROTOCOL_VERSION:
        return Rejected(f"unsupported protocol version {obj.get('v')!r} (expected {PROTOCOL_VERSION})", text)
    if "pressure_kpa" not in obj or obj["pressure_kpa"] is None:
        return Rejected("missing pressure_kpa", text)
    p = obj["pressure_kpa"]
    if isinstance(p, bool) or not isinstance(p, (int, float)):
        return Rejected("pressure_kpa is not a number", text)
    if not math.isfinite(p):
        return Rejected("pressure_kpa is not finite", text)
    dev = obj.get("device_id")
    if not isinstance(dev, str) or not dev:
        return Rejected("missing device_id", text)
    seq, up = obj.get("seq"), obj.get("uptime_ms")
    for name, val in (("seq", seq), ("uptime_ms", up)):
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            return Rejected(f"missing or invalid {name}", text)
    return Packet(dev, seq, up, float(p), text)


# Results from SequenceTracker.check
OK, DUPLICATE, INTERRUPT = "ok", "duplicate", "interrupt"


class SequenceTracker:
    """Detects duplicate packets, skipped sequence numbers and board restarts."""

    def __init__(self, memory: int = 64):
        self.last: Packet | None = None
        self.recent: deque[tuple] = deque(maxlen=memory)

    def reset(self) -> None:
        """Forget history (call after a reconnect)."""
        self.last = None
        self.recent.clear()

    def check(self, pkt: Packet) -> tuple[str, str | None]:
        key = (pkt.device_id, pkt.seq, pkt.uptime_ms, pkt.pressure_kpa)
        if key in self.recent:
            return DUPLICATE, f"duplicate packet (seq {pkt.seq})"
        last = self.last
        verdict: tuple[str, str | None] = (OK, None)
        if last is not None:
            if pkt.device_id != last.device_id:
                verdict = (INTERRUPT, f"Device changed from {last.device_id} to {pkt.device_id}")
            elif pkt.uptime_ms < last.uptime_ms or (pkt.seq < last.seq):
                verdict = (INTERRUPT, f"Board restart detected (seq {last.seq}->{pkt.seq}, "
                                      f"uptime {last.uptime_ms}->{pkt.uptime_ms} ms)")
            elif pkt.seq == last.seq:
                return DUPLICATE, f"duplicate sequence number {pkt.seq} with different content"
            elif pkt.seq > last.seq + 1:
                verdict = (INTERRUPT, f"Skipped {pkt.seq - last.seq - 1} packet(s) "
                                      f"(seq {last.seq}->{pkt.seq})")
        self.last = pkt
        self.recent.append(key)
        return verdict


class SerialClock:
    """Turns device uptime into run elapsed seconds.

    Within one segment elapsed follows the board's uptime_ms, so USB buffering
    jitter does not look like a gap. After a restart or reconnect a new segment
    starts at the host's elapsed time, never going backwards.
    """

    def __init__(self):
        self.seg_host = None
        self.seg_uptime = None
        self.last = None

    def new_segment(self) -> None:
        self.seg_host = None

    def elapsed(self, uptime_ms: int, host_elapsed: float) -> float:
        if self.seg_host is None:
            start = host_elapsed if self.last is None else max(host_elapsed, self.last + 0.001)
            start = round(start, 3)
            self.seg_host, self.seg_uptime = start, uptime_ms
        t = round(self.seg_host + (uptime_ms - self.seg_uptime) / 1000.0, 3)
        self.last = t
        return t


class LineBuffer:
    """Collects bytes from timed serial reads and returns complete lines.
    (pyserial's readline returns half a line on timeout; this does not.)"""

    def __init__(self):
        self.buf = b""

    def feed(self, data: bytes) -> list[bytes]:
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        if len(self.buf) > MAX_LINE_BYTES * 4:  # runaway line with no newline
            lines.append(self.buf)
            self.buf = b""
        return [ln.rstrip(b"\r") for ln in lines]

    def clear(self) -> None:
        self.buf = b""
