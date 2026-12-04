"""Regenerate fixtures/demo.csv deterministically (SIMULATED data).

Seconds 0-39 at 12 kPa, second 40 at 17 (isolated spike), 41-49 at 12,
50-59 at 15 (sustained deviation), 60-69 at 12 (recovery).
Expected with default settings: no alert from the spike, ALERT at 54 s,
RECOVERY at 64 s.
"""
from pathlib import Path


def demo_rows():
    for t in range(70):
        if t == 40:
            p = 17.0
        elif 50 <= t <= 59:
            p = 15.0
        else:
            p = 12.0
        yield t, p


def write(path=Path(__file__).with_name("demo.csv")):
    with open(path, "w", newline="", encoding="utf-8") as f:
        f.write("elapsed_s,pressure_kpa\n")
        for t, p in demo_rows():
            f.write(f"{t},{p:.1f}\n")
    return path


if __name__ == "__main__":
    print(f"Wrote {write()}")
