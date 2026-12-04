"""Detector rules on SYNTHETIC sequences: boundaries, direction, freshness, interruptions."""
import pytest

from detector import ALERT, CALIBRATING, NORMAL, STALE, Detector, DetectorSettings
from helpers import calibrated, feed, kinds


def test_alert_boundary_exactly_2_kpa_never_alerts():
    d, t = calibrated(12.0)
    ev, t, res = feed(d, t, [14.0] * 20)          # deviation exactly +2.0
    assert "ALERT" not in [e.kind for e in ev]
    assert all(r.alert_pending == 0 for r in res)
    ev, t, _ = feed(d, t, [10.0] * 20)            # exactly -2.0
    assert "ALERT" not in [e.kind for e in ev]


def test_just_over_2_kpa_alerts():
    d, t = calibrated(12.0)
    ev, _, _ = feed(d, t, [14.01] * 10)
    assert [k for k, _ in kinds(ev)] == ["ALERT"]


def test_clear_boundary_exactly_1_kpa_is_inclusive():
    d, t = calibrated(12.0)
    ev, t, _ = feed(d, t, [15.0] * 7)             # window fills at 4th, alert at 6th
    assert d.state == ALERT
    ev, t, _ = feed(d, t, [13.0] * 7)             # exactly +1.0 -> counts as within
    assert [k for k, _ in kinds(ev)] == ["RECOVERY"]
    d2, t2 = calibrated(12.0)
    feed(d2, t2, [15.0] * 7)
    ev, _, _ = feed(d2, t2 + 7, [11.0] * 7)       # exactly -1.0
    assert [k for k, _ in kinds(ev)] == ["RECOVERY"]


def test_hysteresis_band_does_not_clear():
    d, t = calibrated(12.0)
    feed(d, t, [15.0] * 7)
    ev, _, res = feed(d, t + 7, [13.5] * 10)      # 1.5 kPa: neither alert nor clear
    assert ev == [] and d.state == ALERT
    assert all(r.clear_pending == 0 for r in res)


def test_downward_deviation_alerts_and_recovers():
    d, t = calibrated(12.0)
    ev, t, _ = feed(d, t, [12.0] * 5 + [9.0] * 10 + [12.0] * 10)
    k = kinds(ev)
    assert [x for x, _ in k] == ["ALERT", "RECOVERY"]
    alert = ev[0]
    assert "below baseline" in alert.reason
    assert alert.details["deviation_kpa"] == pytest.approx(-3.0)
    # 5 normal (t=30..34), drop at 35; median flips at 37; 3rd smoothed at 39
    assert k[0] == ("ALERT", 39.0)
    assert ev[1].details["peak_deviation_kpa"] == pytest.approx(-3.0)


def test_pending_count_resets_when_condition_fails():
    d, t = calibrated(12.0)
    # Two smoothed readings over, then one back to normal, then two over: never 3 in a row.
    d.s.smoothing_window = 1  # direct smoothed control for this unit test
    ev, _, res = feed(d, t, [15, 15, 12, 15, 15, 12])
    assert ev == []
    assert [r.alert_pending for r in res] == [1, 2, 0, 1, 2, 0]


def test_zero_is_a_valid_pressure():
    d = Detector()
    r = d.process(0.0, 0.0)
    assert r.freshness == "FRESH" and r.state == CALIBRATING
    d2, t = calibrated(0.0)
    assert d2.baseline == 0.0


def test_non_finite_values_refused_by_detector():
    d = Detector()
    for bad in (float("nan"), float("inf"), -float("inf")):
        with pytest.raises(ValueError):
            d.process(0.0, bad)


def test_stale_after_more_than_3_s_preserves_open_alert_and_resets_counts():
    d, t = calibrated(12.0)
    _, t, _ = feed(d, t, [15.0] * 7)              # alert opened at t=36
    assert d.state == ALERT
    _, t, _ = feed(d, t, [12.0] * 4)              # median flips at 3rd: clear 2/3 at t=40
    assert d.clear_pending == 2
    last = t - 1                                  # 40
    assert d.tick(last + 3.0) == []               # exactly 3 s: not yet stale
    ev = d.tick(last + 3.5)
    assert [e.kind for e in ev] == ["DATA_STALE"]
    assert ev[0].elapsed_s == last + 3.0
    assert d.freshness == STALE and d.state == ALERT
    assert d.clear_pending == 0 and d._window == []
    # Fresh data returns: no recovery until 5 fresh readings + 3 smoothed in band.
    ev, _, res = feed(d, last + 4.0, [12.0] * 7)
    assert [e.kind for e in ev] == ["DATA_FRESH", "RECOVERY"]
    assert ev[1].elapsed_s == last + 4.0 + 6      # 7th fresh reading


def test_interruption_during_open_alert_cannot_create_recovery():
    d, t = calibrated(12.0)
    _, t, _ = feed(d, t, [15.0] * 7)
    _, t, _ = feed(d, t, [12.0] * 4)
    assert d.state == ALERT and d.clear_pending == 2   # one more would clear
    ev = d.interrupt("Skipped 3 packet(s)", t)
    assert [e.kind for e in ev] == ["INTERRUPTION"]
    assert d.state == ALERT and d.clear_pending == 0
    ev, _, res = feed(d, t, [12.0] * 6)
    assert "RECOVERY" not in [e.kind for e in ev]       # window refilling, only 2 smoothed
    assert d.state == ALERT
    ev, _, _ = feed(d, t + 6, [12.0])
    assert [e.kind for e in ev] == ["RECOVERY"]


def test_time_gap_in_file_breaks_consecutive_evidence():
    d, t = calibrated(12.0)
    _, t, _ = feed(d, t, [15.0] * 6)                    # alert pending 2/3
    assert d.alert_pending == 2
    r = d.process(t + 1.0, 15.0)                        # 2 s step > 1.5 s max gap
    assert [e.kind for e in r.events] == ["INTERRUPTION"]
    assert r.state == NORMAL and r.alert_pending == 0 and r.smoothed_kpa is None


def test_calibration_restarts_after_gap():
    d = Detector()
    for t in range(20):
        d.process(float(t), 12.0)
    r = d.process(25.0, 12.0)                           # 6 s gap -> stale -> restart
    kinds_ = [e.kind for e in r.events]
    assert "DATA_STALE" in kinds_ and "CALIBRATION_RESTARTED" in kinds_
    for t in range(26, 54):
        assert d.process(float(t), 12.0).events == []
    r = d.process(54.0, 12.0)                           # 30th reading after restart (25..54)
    assert [e.kind for e in r.events] == ["CALIBRATED"]
    assert r.events[0].details["from_s"] == 25.0


def test_settings_are_adjustable():
    s = DetectorSettings(alert_threshold_kpa=4.0, clear_threshold_kpa=0.5, alert_count=2)
    d, t = calibrated(12.0, s)
    ev, _, _ = feed(d, t, [15.0] * 10)                  # 3 kPa < 4: no alert
    assert ev == []
    with pytest.raises(ValueError):
        DetectorSettings(alert_threshold_kpa=1.0, clear_threshold_kpa=2.0).validate()
