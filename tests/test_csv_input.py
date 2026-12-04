"""CSV input contract (SYNTHETIC files)."""
import io

import pytest

from collector import Console, replay_csv
from detector import DetectorSettings
from inputs import CsvFormatError, CsvRow, Rejected, read_csv
from storage import Store


def write(tmp_path, body, name="x.csv"):
    p = tmp_path / name
    p.write_text(body)
    return p


def test_rows_validated_and_rejections_explained(tmp_path):
    p = write(tmp_path, "elapsed_s,pressure_kpa\n0,12\n1,\n2,abc\n3,nan\n4,inf\n4,12\n3.5,12\n,12\n5,0\n6,-1.5\n")
    out = list(read_csv(p))
    ok = [(r.elapsed_s, r.pressure_kpa) for r in out if isinstance(r, CsvRow)]
    bad = [r.reason for r in out if isinstance(r, Rejected)]
    assert ok == [(0.0, 12.0), (5.0, 0.0), (6.0, -1.5)]          # zero and negative are valid
    assert len(bad) == 7
    for needle in ("missing pressure", "not a number", "not finite", "does not increase", "elapsed_s missing"):
        assert any(needle in b for b in bad), needle


@pytest.mark.parametrize("body,msg", [
    ("time,p\n0,12\n", "first line"),
    ("elapsed_s,pressure_kpa\n1,12\n", "start at 0"),
])
def test_file_level_errors(tmp_path, body, msg):
    with pytest.raises(CsvFormatError, match=msg):
        list(read_csv(write(tmp_path, body)))


def test_missing_file_is_clear_error(tmp_path):
    with pytest.raises(CsvFormatError, match="not found"):
        list(read_csv(tmp_path / "nope.csv"))


def test_gap_in_file_time_marks_stale_and_run_completes(tmp_path):
    rows = "".join(f"{t},12\n" for t in range(0, 40)) + "".join(f"{t},12\n" for t in range(45, 50))
    p = write(tmp_path, "elapsed_s,pressure_kpa\n" + rows)
    st = Store(tmp_path / "d.db")
    rid, sess = replay_csv(p, store=st, settings=DetectorSettings(), paced=False, keys=False,
                           console=Console(verbose=False, stream=io.StringIO()))
    k = [(e.kind, e.elapsed_s) for e in sess.all_events]
    assert ("DATA_STALE", 42.0) in k and ("DATA_FRESH", 45.0) in k
    assert k[-1] == ("RUN_COMPLETE", 49.0)
    assert st.conn.execute("SELECT status FROM runs WHERE run_id=?", (rid,)).fetchone() == ("COMPLETE",)


def test_rejected_rows_are_counted_in_run(tmp_path):
    p = write(tmp_path, "elapsed_s,pressure_kpa\n0,12\n1,\n2,12\n")
    st = Store(tmp_path / "d.db")
    rid, sess = replay_csv(p, store=st, settings=DetectorSettings(), paced=False, keys=False,
                           console=Console(verbose=False, stream=io.StringIO()))
    assert st.conn.execute("SELECT accepted, rejected FROM runs WHERE run_id=?", (rid,)).fetchone() == (2, 1)
    assert sess.reject_reasons == {"missing pressure": 1}
