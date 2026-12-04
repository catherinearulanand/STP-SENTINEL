"""STP Sentinel pressure-deviation detector.

Pure logic: no files, no clocks, no hardware. The collector feeds it samples
and tells it about interruptions; it returns what happened. That is why the
same detector runs for CSV replay and for ESP32 USB input.

Time is always "elapsed seconds" on the run's own scale (file time for CSV,
device time for USB). Wall-clock arrival time is handled by the collector.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass, field

# Detector states
CALIBRATING = "CALIBRATING"
NORMAL = "NORMAL"
ALERT = "ALERT"

# Freshness states (tracked separately from the alert)
WAITING = "WAITING"  # nothing received yet
FRESH = "FRESH"
STALE = "STALE"

EPS = 1e-9  # protects the exact-boundary comparisons from float noise


@dataclass
class DetectorSettings:
    """Adjustable SIMULATION settings. Physical thresholds must be chosen only
    after comparing real normal and restriction runs."""

    calibration_samples: int = 30  # consecutive valid 1 s readings for baseline
    smoothing_window: int = 5  # readings per median
    alert_threshold_kpa: float = 2.0  # open alert when |smoothed - baseline| > this
    clear_threshold_kpa: float = 1.0  # clear alert when |smoothed - baseline| <= this
    alert_count: int = 3  # consecutive smoothed readings needed to open
    clear_count: int = 3  # consecutive smoothed readings needed to clear
    stale_after_s: float = 3.0  # DATA STALE after MORE than this without valid data
    max_gap_s: float = 1.5  # larger step between samples breaks "consecutive"

    def validate(self) -> None:
        if self.calibration_samples < 1 or self.smoothing_window < 1:
            raise ValueError("calibration_samples and smoothing_window must be >= 1")
        if self.alert_count < 1 or self.clear_count < 1:
            raise ValueError("alert_count and clear_count must be >= 1")
        if not (0 <= self.clear_threshold_kpa <= self.alert_threshold_kpa):
            raise ValueError("need 0 <= clear_threshold_kpa <= alert_threshold_kpa")
        if self.stale_after_s <= 0 or self.max_gap_s <= 0:
            raise ValueError("stale_after_s and max_gap_s must be positive")

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Event:
    kind: str  # CALIBRATED, CALIBRATION_RESTARTED, ALERT, RECOVERY, DATA_STALE, DATA_FRESH, INTERRUPTION
    elapsed_s: float
    reason: str
    details: dict = field(default_factory=dict)


@dataclass
class SampleResult:
    elapsed_s: float
    pressure_kpa: float
    smoothed_kpa: float | None
    deviation_kpa: float | None  # signed: smoothed - baseline
    state: str
    freshness: str
    alert_pending: int
    clear_pending: int
    events: list[Event]


def _fmt(x: float) -> str:
    return f"{x:g}"


class Detector:
    def __init__(self, settings: DetectorSettings | None = None):
        self.s = settings or DetectorSettings()
        self.s.validate()
        self.state = CALIBRATING
        self.freshness = WAITING
        self.baseline: float | None = None
        self._calib: list[tuple[float, float]] = []
        self._window: list[float] = []
        self.alert_pending = 0
        self.clear_pending = 0
        self._pending_values: list[tuple[float, float]] = []  # (elapsed, deviation) supporting alert_pending
        self.last_valid_elapsed: float | None = None
        self._reference_elapsed = 0.0  # used for staleness before the first sample
        self._segment_start = True  # next sample starts a new consecutive segment
        self.alert_open: dict | None = None  # info about the currently open alert
        self.last_smoothed: float | None = None

    # ------------------------------------------------------------------ helpers
    def _reset_evidence(self) -> None:
        """Drop smoothing window and pending counts. Open alert is preserved."""
        self._window.clear()
        self.alert_pending = 0
        self.clear_pending = 0
        self._pending_values.clear()

    def _break_segment(self, elapsed: float, why: str, events: list[Event]) -> None:
        self._reset_evidence()
        self._segment_start = True
        if self.state == CALIBRATING and self._calib:
            n = len(self._calib)
            self._calib.clear()
            events.append(
                Event(
                    "CALIBRATION_RESTARTED",
                    elapsed,
                    f"Calibration restarted after {why}; {n} of "
                    f"{self.s.calibration_samples} readings discarded.",
                    {"discarded": n},
                )
            )

    # --------------------------------------------------------------- public API
    def tick(self, now_elapsed: float) -> list[Event]:
        """Call regularly (and before each sample) to track data freshness."""
        events: list[Event] = []
        if self.freshness == STALE:
            return events
        ref = self.last_valid_elapsed if self.last_valid_elapsed is not None else self._reference_elapsed
        if now_elapsed - ref > self.s.stale_after_s + EPS:
            stale_at = ref + self.s.stale_after_s
            self.freshness = STALE
            note = " Open alert kept until fresh readings confirm recovery." if self.state == ALERT else ""
            events.append(
                Event(
                    "DATA_STALE",
                    stale_at,
                    f"No valid pressure for more than {_fmt(self.s.stale_after_s)} s "
                    f"(last valid at {ref:.1f} s). Smoothing and pending counts reset.{note}",
                    {"last_valid_elapsed_s": self.last_valid_elapsed},
                )
            )
            self._break_segment(stale_at, "stale data", events)
        return events

    def interrupt(self, reason: str, elapsed: float) -> list[Event]:
        """Break consecutive evidence: skipped sequence, board restart, reconnect."""
        events = [
            Event(
                "INTERRUPTION",
                elapsed,
                f"{reason}. Consecutive evidence restarted"
                + ("; open alert kept." if self.state == ALERT else "."),
                {"cause": reason},
            )
        ]
        self._break_segment(elapsed, reason, events)
        return events

    def process(self, elapsed: float, pressure: float) -> SampleResult:
        if not math.isfinite(pressure) or not math.isfinite(elapsed):
            raise ValueError("detector only accepts finite, validated values")
        events: list[Event] = []
        events += self.tick(elapsed)

        # A step bigger than max_gap_s means the readings are not consecutive.
        if (
            not self._segment_start
            and self.last_valid_elapsed is not None
            and elapsed - self.last_valid_elapsed > self.s.max_gap_s + EPS
        ):
            gap = elapsed - self.last_valid_elapsed
            events += self.interrupt(f"Gap of {gap:.1f} s in sample time", elapsed)

        if self.freshness != FRESH:
            if self.freshness == STALE:
                events.append(Event("DATA_FRESH", elapsed, "Valid pressure received again."))
            self.freshness = FRESH
        self.last_valid_elapsed = elapsed
        self._segment_start = False

        smoothed = deviation = None
        if self.state == CALIBRATING:
            self._calib.append((elapsed, pressure))
            if len(self._calib) >= self.s.calibration_samples:
                vals = [p for _, p in self._calib]
                self.baseline = float(statistics.median(vals))
                t0, t1 = self._calib[0][0], self._calib[-1][0]
                events.append(
                    Event(
                        "CALIBRATED",
                        elapsed,
                        f"Baseline fixed at {self.baseline:.2f} kPa (median of "
                        f"{len(vals)} readings, {t0:.1f}-{t1:.1f} s).",
                        {"baseline_kpa": self.baseline, "from_s": t0, "to_s": t1,
                         "min_kpa": min(vals), "max_kpa": max(vals)},
                    )
                )
                self.state = NORMAL
                self._calib.clear()
                self._reset_evidence()
        else:
            self._window.append(pressure)
            if len(self._window) > self.s.smoothing_window:
                self._window.pop(0)
            if len(self._window) == self.s.smoothing_window:
                smoothed = float(statistics.median(self._window))
                deviation = smoothed - self.baseline
                self.last_smoothed = smoothed
                events += self._evaluate(elapsed, smoothed, deviation)

        return SampleResult(elapsed, pressure, smoothed, deviation, self.state,
                            self.freshness, self.alert_pending, self.clear_pending, events)

    # --------------------------------------------------------------- decisions
    def _evaluate(self, elapsed: float, smoothed: float, deviation: float) -> list[Event]:
        s = self.s
        events: list[Event] = []
        mag = abs(deviation)
        if self.state == NORMAL:
            if mag > s.alert_threshold_kpa + EPS:
                self.alert_pending += 1
                self._pending_values.append((elapsed, deviation))
            else:
                self.alert_pending = 0
                self._pending_values.clear()
            if self.alert_pending >= s.alert_count:
                devs = [d for _, d in self._pending_values]
                if all(d > 0 for d in devs):
                    word = "above"
                elif all(d < 0 for d in devs):
                    word = "below"
                else:
                    word = "away from"
                onset = self._pending_values[0][0]
                self.alert_open = {"opened_s": elapsed, "onset_s": onset, "direction": word,
                                   "peak_dev_kpa": max(devs, key=abs)}
                events.append(
                    Event(
                        "ALERT",
                        elapsed,
                        f"Pressure stayed more than {_fmt(s.alert_threshold_kpa)} kPa {word} "
                        f"baseline for {s.alert_count} smoothed readings "
                        f"(smoothed {smoothed:.2f} kPa, deviation {deviation:+.2f} kPa).",
                        {"baseline_kpa": self.baseline, "smoothed_kpa": smoothed,
                         "deviation_kpa": deviation, "onset_s": onset, "direction": word},
                    )
                )
                self.state = ALERT
                self.alert_pending = 0
                self._pending_values.clear()
                self.clear_pending = 0
        elif self.state == ALERT:
            if abs(deviation) > abs(self.alert_open["peak_dev_kpa"]):
                self.alert_open["peak_dev_kpa"] = deviation
            if mag <= s.clear_threshold_kpa + EPS:
                self.clear_pending += 1
            else:
                self.clear_pending = 0
            if self.clear_pending >= s.clear_count:
                info = self.alert_open
                duration = elapsed - info["opened_s"]
                events.append(
                    Event(
                        "RECOVERY",
                        elapsed,
                        f"Pressure returned within {_fmt(s.clear_threshold_kpa)} kPa of baseline for "
                        f"{s.clear_count} smoothed readings. Alert lasted {duration:.1f} s "
                        f"(opened {info['opened_s']:.1f} s); largest smoothed deviation "
                        f"{info['peak_dev_kpa']:+.2f} kPa.",
                        {"alert_opened_s": info["opened_s"], "deviation_onset_s": info["onset_s"],
                         "alert_duration_s": duration, "peak_deviation_kpa": info["peak_dev_kpa"],
                         "smoothed_kpa": smoothed},
                    )
                )
                self.state = NORMAL
                self.alert_open = None
                self.clear_pending = 0
                self.alert_pending = 0
        return events
