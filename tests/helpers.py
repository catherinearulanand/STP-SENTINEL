"""Shared test helpers. All data here is SYNTHETIC."""
from detector import Detector, DetectorSettings


def calibrated(baseline=12.0, settings=None):
    """Detector that has just fixed its baseline from 30 readings at t=0..29."""
    d = Detector(settings or DetectorSettings())
    for t in range(d.s.calibration_samples):
        d.process(float(t), baseline)
    assert d.baseline == baseline
    return d, float(d.s.calibration_samples)  # next elapsed time


def feed(det, start, values):
    """Feed values at 1 s spacing; return (events, next_t, results)."""
    events, results, t = [], [], start
    for v in values:
        r = det.process(t, v)
        results.append(r)
        events += r.events
        t += 1.0
    return events, t, results


def kinds(events):
    return [(e.kind, e.elapsed_s) for e in events]
