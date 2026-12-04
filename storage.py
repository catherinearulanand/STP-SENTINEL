"""SQLite storage for STP Sentinel.

The collector is the only writer. The dashboard opens the database read-only,
so refreshing or closing the browser can never change or duplicate data.
WAL mode lets the dashboard read while the collector writes. Every write is a
short transaction (one sample, one event, or one status update).
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

DEFAULT_DB = Path(__file__).resolve().parent / "data" / "stp_sentinel.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id            TEXT PRIMARY KEY,
    created_utc       TEXT NOT NULL,
    source_label      TEXT NOT NULL CHECK (source_label IN ('SIMULATED','RECORDED','LIVE')),
    input_kind        TEXT NOT NULL,          -- csv | serial
    source_detail     TEXT NOT NULL,          -- file path, or port @ baud
    device_id         TEXT,
    units             TEXT NOT NULL DEFAULT 'kPa',
    pressure_ref      TEXT NOT NULL DEFAULT 'unconfirmed',  -- gauge | absolute | unconfirmed
    settings_json     TEXT NOT NULL,
    baseline_kpa      REAL,
    status            TEXT NOT NULL,          -- RUNNING | COMPLETE | STOPPED | ERROR
    detector_state    TEXT,
    freshness         TEXT,
    last_elapsed_s    REAL,
    last_arrival_utc  TEXT,
    last_smoothed_kpa REAL,
    heartbeat_utc     TEXT,
    ended_utc         TEXT,
    accepted          INTEGER NOT NULL DEFAULT 0,
    rejected          INTEGER NOT NULL DEFAULT 0,
    duplicates        INTEGER NOT NULL DEFAULT 0,
    interruptions     INTEGER NOT NULL DEFAULT 0,
    note              TEXT
);
CREATE TABLE IF NOT EXISTS readings (
    run_id         TEXT NOT NULL REFERENCES runs(run_id),
    sample_index   INTEGER NOT NULL,
    elapsed_s      REAL NOT NULL,   -- sample time on the run's own scale
    arrival_utc    TEXT NOT NULL,   -- when the collector received it
    pressure_kpa   REAL NOT NULL,
    smoothed_kpa   REAL,
    deviation_kpa  REAL,
    detector_state TEXT NOT NULL,
    freshness      TEXT NOT NULL,
    alert_pending  INTEGER NOT NULL,
    clear_pending  INTEGER NOT NULL,
    device_id      TEXT,
    seq            INTEGER,
    uptime_ms      INTEGER,
    PRIMARY KEY (run_id, sample_index)
);
CREATE TABLE IF NOT EXISTS events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       TEXT NOT NULL REFERENCES runs(run_id),
    elapsed_s    REAL,
    arrival_utc  TEXT NOT NULL,
    kind         TEXT NOT NULL,
    reason       TEXT NOT NULL,
    details_json TEXT
);
CREATE TABLE IF NOT EXISTS rejects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL REFERENCES runs(run_id),
    arrival_utc TEXT NOT NULL,
    elapsed_s   REAL,
    category    TEXT NOT NULL,   -- rejected | duplicate
    reason      TEXT NOT NULL,
    raw         TEXT
);
-- Operator records, kept apart from detector input.
CREATE TABLE IF NOT EXISTS markers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL REFERENCES runs(run_id),
    elapsed_s   REAL NOT NULL,
    utc         TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('RESTRICTION','RESTORATION')),
    note        TEXT,
    origin      TEXT NOT NULL    -- keyboard | file
);
CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id);
CREATE INDEX IF NOT EXISTS idx_rejects_run ON rejects(run_id);
CREATE INDEX IF NOT EXISTS idx_markers_run ON markers(run_id);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


class Store:
    """Writer used by the collector."""

    def __init__(self, path: str | Path = DEFAULT_DB):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=10)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def create_run(self, *, source_label: str, input_kind: str, source_detail: str,
                   settings: dict, device_id: str | None = None, units: str = "kPa",
                   pressure_ref: str = "unconfirmed", note: str | None = None) -> str:
        run_id = new_run_id()
        now = utc_now()
        with self.conn:
            self.conn.execute(
                "INSERT INTO runs (run_id, created_utc, source_label, input_kind, source_detail,"
                " device_id, units, pressure_ref, settings_json, status, detector_state, freshness,"
                " heartbeat_utc, note) VALUES (?,?,?,?,?,?,?,?,?,'RUNNING','CALIBRATING','WAITING',?,?)",
                (run_id, now, source_label, input_kind, source_detail, device_id, units,
                 pressure_ref, json.dumps(settings), now, note),
            )
        return run_id

    def add_reading(self, run_id: str, idx: int, res, arrival_utc: str, *, baseline=None,
                    device_id=None, seq=None, uptime_ms=None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO readings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, idx, res.elapsed_s, arrival_utc, res.pressure_kpa, res.smoothed_kpa,
                 res.deviation_kpa, res.state, res.freshness, res.alert_pending,
                 res.clear_pending, device_id, seq, uptime_ms),
            )
            self.conn.execute(
                "UPDATE runs SET accepted = accepted + 1, detector_state=?, freshness=?,"
                " last_elapsed_s=?, last_arrival_utc=?, heartbeat_utc=?,"
                " last_smoothed_kpa=COALESCE(?, last_smoothed_kpa),"
                " baseline_kpa=COALESCE(?, baseline_kpa), device_id=COALESCE(?, device_id)"
                " WHERE run_id=?",
                (res.state, res.freshness, res.elapsed_s, arrival_utc, arrival_utc,
                 res.smoothed_kpa, baseline, device_id, run_id),
            )

    def add_events(self, run_id: str, events, arrival_utc: str | None = None,
                   state: str | None = None, freshness: str | None = None) -> None:
        if not events:
            return
        now = arrival_utc or utc_now()
        n_int = sum(1 for e in events if e.kind == "INTERRUPTION")
        with self.conn:
            self.conn.executemany(
                "INSERT INTO events (run_id, elapsed_s, arrival_utc, kind, reason, details_json)"
                " VALUES (?,?,?,?,?,?)",
                [(run_id, e.elapsed_s, now, e.kind, e.reason, json.dumps(e.details)) for e in events],
            )
            self.conn.execute(
                "UPDATE runs SET interruptions = interruptions + ?,"
                " detector_state=COALESCE(?, detector_state), freshness=COALESCE(?, freshness)"
                " WHERE run_id=?",
                (n_int, state, freshness, run_id),
            )

    def add_reject(self, run_id: str, category: str, reason: str, raw: str | None,
                   elapsed_s: float | None = None) -> None:
        col = "duplicates" if category == "duplicate" else "rejected"
        with self.conn:
            self.conn.execute(
                "INSERT INTO rejects (run_id, arrival_utc, elapsed_s, category, reason, raw)"
                " VALUES (?,?,?,?,?,?)",
                (run_id, utc_now(), elapsed_s, category, reason, (raw or "")[:500]),
            )
            self.conn.execute(f"UPDATE runs SET {col} = {col} + 1 WHERE run_id=?", (run_id,))

    def add_marker(self, run_id: str, kind: str, elapsed_s: float, note: str | None,
                   origin: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO markers (run_id, elapsed_s, utc, kind, note, origin) VALUES (?,?,?,?,?,?)",
                (run_id, elapsed_s, utc_now(), kind, note, origin),
            )

    def heartbeat(self, run_id: str, freshness: str | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE runs SET heartbeat_utc=?, freshness=COALESCE(?, freshness) WHERE run_id=?",
                (utc_now(), freshness, run_id),
            )

    def finish_run(self, run_id: str, status: str) -> None:
        now = utc_now()
        with self.conn:
            self.conn.execute(
                "UPDATE runs SET status=?, ended_utc=?, heartbeat_utc=? WHERE run_id=?",
                (status, now, now, run_id),
            )


# ---------------------------------------------------------------- read side
def connect_readonly(path: str | Path = DEFAULT_DB) -> sqlite3.Connection | None:
    """Read-only connection for the dashboard; None if no database yet."""
    path = Path(path)
    if not path.exists():
        return None
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    return conn


def list_runs(conn) -> pd.DataFrame:
    try:
        return pd.read_sql_query(
            "SELECT r.*, (SELECT COUNT(*) FROM events e WHERE e.run_id=r.run_id AND e.kind='ALERT') AS alerts"
            " FROM runs r ORDER BY created_utc DESC", conn)
    except Exception:  # database exists but schema not yet created
        return pd.DataFrame()


def get_run(conn, run_id: str) -> dict | None:
    df = pd.read_sql_query("SELECT * FROM runs WHERE run_id=?", conn, params=(run_id,))
    return None if df.empty else df.iloc[0].to_dict()


def readings(conn, run_id: str) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT * FROM readings WHERE run_id=? ORDER BY sample_index", conn, params=(run_id,))


def events(conn, run_id: str) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT run_id, elapsed_s, arrival_utc, kind, reason, details_json FROM events"
        " WHERE run_id=? ORDER BY id", conn, params=(run_id,))


def markers(conn, run_id: str) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT run_id, elapsed_s, utc, kind, note, origin FROM markers WHERE run_id=?"
        " ORDER BY elapsed_s", conn, params=(run_id,))


def rejects(conn, run_id: str) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT run_id, arrival_utc, elapsed_s, category, reason, raw FROM rejects WHERE run_id=?"
        " ORDER BY id", conn, params=(run_id,))


def export_readings_csv(conn, run_id: str) -> str:
    run = get_run(conn, run_id) or {}
    df = readings(conn, run_id)
    df.insert(1, "source_label", run.get("source_label"))
    df.insert(2, "units", run.get("units"))
    df.insert(3, "pressure_ref", run.get("pressure_ref"))
    df["baseline_kpa"] = run.get("baseline_kpa")
    return df.to_csv(index=False)


def export_replay_csv(conn, run_id: str) -> str:
    """elapsed_s,pressure_kpa only, time shifted to start at 0: ready for
    `collector.py csv <file> --label RECORDED`."""
    df = readings(conn, run_id)[["elapsed_s", "pressure_kpa"]]
    if not df.empty:
        df = df.assign(elapsed_s=(df["elapsed_s"] - df["elapsed_s"].iloc[0]).round(3))
    return df.to_csv(index=False)


def export_events_csv(conn, run_id: str) -> str:
    """Detector events, operator markers and rejected inputs in one timeline."""
    run = get_run(conn, run_id) or {}
    ev = events(conn, run_id).rename(columns={"arrival_utc": "utc"})
    ev.insert(1, "record_type", "detector_event")
    mk = markers(conn, run_id).rename(columns={"note": "reason"})
    mk.insert(1, "record_type", "operator_marker")
    rj = rejects(conn, run_id).rename(columns={"arrival_utc": "utc", "category": "kind"})
    rj.insert(1, "record_type", "input_rejected")
    frames = [f for f in (ev, mk, rj) if not f.empty]
    if not frames:
        out = pd.DataFrame(columns=["run_id", "record_type", "elapsed_s", "utc", "kind", "reason"])
    else:
        out = pd.concat(frames, ignore_index=True, sort=False)
        out = out.sort_values(["elapsed_s", "utc"], na_position="last", kind="stable")
    out.insert(1, "source_label", run.get("source_label"))
    return out.to_csv(index=False)


def detection_delays(ev: pd.DataFrame, mk: pd.DataFrame) -> list[dict]:
    """Delay from each operator marker to the next matching detector event."""
    out = []
    for _, m in mk.iterrows():
        target = "ALERT" if m["kind"] == "RESTRICTION" else "RECOVERY"
        later = ev[(ev["kind"] == target) & (ev["elapsed_s"] >= m["elapsed_s"])]
        hit = later.iloc[0]["elapsed_s"] if not later.empty else None
        out.append({"marker": m["kind"], "marker_elapsed_s": m["elapsed_s"],
                    "detector_event": target, "event_elapsed_s": hit,
                    "delay_s": None if hit is None else round(hit - m["elapsed_s"], 3)})
    return out
