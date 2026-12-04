"""STP Sentinel operator dashboard (read-only).

    streamlit run dashboard.py

Reads the SQLite database written by collector.py. It never writes, so
closing or refreshing the browser cannot stop collection or duplicate data.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import altair as alt
import pandas as pd
import streamlit as st

import storage

DB_PATH = os.environ.get("STP_SENTINEL_DB", str(storage.DEFAULT_DB))
REFRESH = os.environ.get("STP_SENTINEL_REFRESH", "1s")
DEMO_NOTE = os.environ.get("STP_SENTINEL_DEMO_NOTE")  # set only by streamlit_app.py (hosted demo)

COLORS = {
    "raw": "#9c9c9c", "smoothed": "#257de0", "baseline": "#666666",
    "ALERT": "#ec4647", "RECOVERY": "#008a17", "DATA_STALE": "#f47230",
    "INTERRUPTION": "#9c9c9c", "RESTRICTION": "#6a4ce2", "RESTORATION": "#6a4ce2",
}
LABEL_TEXT = {
    "SIMULATED": "SIMULATED data: generated for testing, not a physical measurement.",
    "RECORDED": "RECORDED data: replay of a file captured from hardware.",
    "LIVE": "LIVE data from the ESP32 over USB.",
}

st.set_page_config(page_title="STP Sentinel", page_icon=":material/monitoring:", layout="wide")


def _age_s(iso: str | None) -> float | None:
    if not iso or (isinstance(iso, float) and pd.isna(iso)):
        return None
    t = datetime.fromisoformat(iso)
    return (datetime.now(timezone.utc) - t).total_seconds()


def _fmt_age(a: float | None) -> str:
    if a is None:
        return "no samples"
    if a < 120:
        return f"{a:.0f} s"
    if a < 7200:
        return f"{a / 60:.0f} min"
    return f"{a / 3600:.1f} h"


def _num(x):
    return None if x is None or (isinstance(x, float) and pd.isna(x)) else x


def feed_status(run: dict, settings: dict) -> tuple[str, str]:
    """Return (level, text) for the freshness banner. level: ok|info|warn|error."""
    age = _age_s(run.get("last_arrival_utc"))
    hb = _age_s(run.get("heartbeat_utc"))
    stale_after = float(settings.get("stale_after_s", 3.0))
    status = run["status"]
    if status == "RUNNING":
        if hb is not None and hb > max(5.0, stale_after + 2):
            return "error", (f"DATA STALE: the collector has not reported for {_fmt_age(hb)}. "
                             "It may have been closed or crashed. Check the collector terminal.")
        if run.get("freshness") == "STALE" or age is None and hb is not None and hb > stale_after \
                or (age is not None and age > stale_after):
            return "error", (f"DATA STALE: no valid pressure for {_fmt_age(age)}. "
                             "Smoothing restarted; any open alert stays open until fresh readings confirm recovery.")
        return "ok", f"Receiving data. Latest sample {_fmt_age(age)} ago."
    if status == "COMPLETE":
        return "info", "Replay complete: end of file reached. No new data is expected for this run."
    if run["source_label"] == "LIVE":
        return "warn", (f"DATA STALE: live feed {status.lower()}. Last sample {_fmt_age(age)} ago; "
                        "this view no longer reflects the pipe.")
    return "warn", f"Run {status.lower()} before the end of the file. Last sample {_fmt_age(age)} ago."


def explanation(run: dict, ev: pd.DataFrame) -> str:
    state = run.get("detector_state")
    key = ev[ev["kind"].isin(["ALERT", "RECOVERY", "CALIBRATED"])]
    last = key.iloc[-1] if not key.empty else None
    if state == "CALIBRATING":
        return ("Calibrating: collecting consecutive valid readings in known-normal conditions "
                "to fix the baseline.")
    if state == "ALERT" and last is not None and last["kind"] == "ALERT":
        return f"ALERT open since {last['elapsed_s']:.1f} s. {last['reason']}"
    if last is not None and last["kind"] == "RECOVERY":
        return f"Normal. Last recovery at {last['elapsed_s']:.1f} s: {last['reason']}"
    if last is not None:
        return f"Normal. {last['reason']}"
    return "Waiting for data."


def chart(rd: pd.DataFrame, ev: pd.DataFrame, mk: pd.DataFrame, run: dict, settings: dict,
          window_s: float | None):
    if rd.empty:
        return None
    t_max = float(rd["elapsed_s"].max())
    t_min = 0.0 if window_s is None else max(0.0, t_max - window_s)
    rd = rd[rd["elapsed_s"] >= t_min]
    ev = ev[(ev["elapsed_s"] >= t_min)]
    mk = mk[(mk["elapsed_s"] >= t_min)] if not mk.empty else mk

    long = pd.concat([
        pd.DataFrame({"elapsed_s": rd["elapsed_s"], "kPa": rd["pressure_kpa"], "series": "Raw pressure"}),
        pd.DataFrame({"elapsed_s": rd["elapsed_s"], "kPa": rd["smoothed_kpa"], "series": "Smoothed (median)"}),
    ]).dropna()
    x = alt.X("elapsed_s:Q", title="Elapsed time (s)", scale=alt.Scale(domain=[t_min, max(t_max, t_min + 10)]))
    color = alt.Color("series:N", title=None, legend=alt.Legend(orient="top"),
                      scale=alt.Scale(domain=["Raw pressure", "Smoothed (median)"],
                                      range=[COLORS["raw"], COLORS["smoothed"]]))
    lines = alt.Chart(long).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=18)).encode(
        x=x, y=alt.Y("kPa:Q", title="Pressure (kPa)", scale=alt.Scale(zero=False)), color=color,
        tooltip=[alt.Tooltip("elapsed_s:Q", title="t (s)"), "series:N",
                 alt.Tooltip("kPa:Q", format=".2f")])
    layers = [lines]

    base = _num(run.get("baseline_kpa"))
    if base is not None:
        a, c = float(settings["alert_threshold_kpa"]), float(settings["clear_threshold_kpa"])
        refs = pd.DataFrame([
            {"y": base, "line": f"Baseline {base:.2f}", "dash": "solid"},
            {"y": base + a, "line": f"Alert ±{a:g}", "dash": "alert"},
            {"y": base - a, "line": f"Alert ±{a:g}", "dash": "alert"},
            {"y": base + c, "line": f"Clear ±{c:g}", "dash": "clear"},
            {"y": base - c, "line": f"Clear ±{c:g}", "dash": "clear"},
        ])
        for dash, sd in (("solid", []), ("alert", [6, 4]), ("clear", [2, 3])):
            layers.append(alt.Chart(refs[refs["dash"] == dash]).mark_rule(
                color=COLORS["baseline"], strokeDash=sd, strokeWidth=1.2).encode(
                y="y:Q", tooltip=["line:N", alt.Tooltip("y:Q", format=".2f", title="kPa")]))
        lab = refs.drop_duplicates("line").assign(x=t_min)
        layers.append(alt.Chart(lab).mark_text(align="left", dx=4, dy=-6, fontSize=11,
                                               color=COLORS["baseline"]).encode(
            x="x:Q", y="y:Q", text="line:N"))

    # alert intervals shaded
    spans, open_t = [], None
    for _, e in ev.sort_values("elapsed_s").iterrows():
        if e["kind"] == "ALERT":
            open_t = e["elapsed_s"]
        elif e["kind"] == "RECOVERY" and open_t is not None:
            spans.append({"start": open_t, "end": e["elapsed_s"]})
            open_t = None
    if open_t is not None or run.get("detector_state") == "ALERT":
        spans.append({"start": open_t if open_t is not None else t_min, "end": t_max})
    if spans:
        layers.insert(0, alt.Chart(pd.DataFrame(spans)).mark_rect(color=COLORS["ALERT"], opacity=0.10)
                      .encode(x="start:Q", x2="end:Q"))

    marks = ev[ev["kind"].isin(["ALERT", "RECOVERY", "DATA_STALE", "INTERRUPTION"])][["elapsed_s", "kind", "reason"]]
    if not mk.empty:
        marks = pd.concat([marks, mk.assign(reason=mk["note"].fillna("operator marker"))
                           [["elapsed_s", "kind", "reason"]].assign(kind=lambda d: "Operator " + d["kind"])])
    if not marks.empty:
        marks = marks.copy()
        marks["label"] = marks["kind"].str.replace("_", " ").str.title()
        dom = ["ALERT", "RECOVERY", "DATA_STALE", "INTERRUPTION", "Operator RESTRICTION", "Operator RESTORATION"]
        rng = [COLORS["ALERT"], COLORS["RECOVERY"], COLORS["DATA_STALE"], COLORS["INTERRUPTION"],
               COLORS["RESTRICTION"], COLORS["RESTORATION"]]
        layers.append(alt.Chart(marks).mark_rule(strokeWidth=2, strokeDash=[4, 2]).encode(
            x="elapsed_s:Q",
            color=alt.Color("kind:N", title="Markers", scale=alt.Scale(domain=dom, range=rng),
                            legend=alt.Legend(orient="bottom")),
            tooltip=[alt.Tooltip("elapsed_s:Q", title="t (s)"), "label:N", "reason:N"]))
        layers.append(alt.Chart(marks).mark_text(angle=270, align="left", baseline="bottom", dx=-4,
                                                 dy=-3, fontSize=11, color="#888888").encode(
            x="elapsed_s:Q", y=alt.value(4), text="label:N"))

    return alt.layer(*layers).resolve_scale(color="independent").properties(height=380)


# ======================================================================== UI
conn = storage.connect_readonly(DB_PATH)
runs = storage.list_runs(conn) if conn else pd.DataFrame()

st.title("STP Sentinel")
st.caption("Pressure-deviation monitor prototype. Reports measured deviation and duration only; "
           "causes are stated only where the operator recorded what happened.")
if DEMO_NOTE:
    st.warning(DEMO_NOTE, icon=":material/science:")

if runs.empty:
    st.info("No runs yet. Start the collector in another terminal, for example:\n\n"
            "`python collector.py csv fixtures\\demo.csv --markers fixtures\\demo_markers.csv`\n\n"
            "This page refreshes by itself and will show the run as soon as it starts.")
    st.caption(f"Database: {DB_PATH}")

    @st.fragment(run_every=REFRESH)
    def _wait():
        c = storage.connect_readonly(DB_PATH)
        if c is not None and not storage.list_runs(c).empty:
            st.rerun()
    _wait()
    st.stop()

with st.sidebar:
    st.header("Run")
    follow = st.toggle("Follow newest run", value=True,
                       help="Switch automatically when the collector starts a new run.")
    ids = runs["run_id"].tolist()
    labels = {r.run_id: f"{r.run_id} · {r.source_label} · {r.status}" for r in runs.itertuples()}
    if follow:
        run_id = ids[0]
        st.write(labels[run_id])
    else:
        run_id = st.selectbox("Select run", ids, format_func=lambda i: labels[i])
    st.header("Chart")
    whole = st.toggle("Whole run", value=False)
    window = None if whole else st.slider("Recent window (s)", 30, 600, 120, step=30)
    st.caption(f"Database: {DB_PATH}")


@st.fragment(run_every=REFRESH)
def live_view(run_id: str, window):
    c = storage.connect_readonly(DB_PATH)
    if follow:
        newest = storage.list_runs(c)["run_id"].iloc[0]
        if newest != run_id:
            st.rerun()
    run = storage.get_run(c, run_id)
    settings = json.loads(run["settings_json"])
    rd, ev, mk = storage.readings(c, run_id), storage.events(c, run_id), storage.markers(c, run_id)

    label = run["source_label"]
    badge = {"SIMULATED": "blue", "RECORDED": "orange", "LIVE": "green"}[label]
    st.markdown(f"### :{badge}-badge[{label}] Run `{run_id}`")
    st.caption(f"{LABEL_TEXT[label]} Source: {run['source_detail']}. Units {run['units']}, "
               f"pressure reference: {run['pressure_ref']}.")

    level, text = feed_status(run, settings)
    {"ok": st.success, "info": st.info, "warn": st.warning, "error": st.error}[level](text)

    m = st.columns(3) + st.columns(3)
    age = _age_s(run.get("last_arrival_utc"))
    state = run.get("detector_state") or "-"
    m[0].metric("Run status", run["status"])
    m[1].metric("Detector", state)
    stale_now = level in ("error", "warn") and "STALE" in text
    data_word = "STALE" if stale_now else ("ENDED" if run["status"] != "RUNNING" else (run.get("freshness") or "-"))
    m[2].metric("Data", data_word)
    m[3].metric("Latest sample age", _fmt_age(age))
    base = _num(run.get("baseline_kpa"))
    m[4].metric("Baseline", f"{base:.2f} kPa" if base is not None else "calibrating")
    sm = _num(run.get("last_smoothed_kpa"))
    m[5].metric("Latest smoothed", f"{sm:.2f} kPa" if sm is not None else "-",
                delta=f"{sm - base:+.2f} kPa from baseline" if sm is not None and base is not None else None,
                delta_color="off")

    msg = explanation(run, ev)
    (st.error if state == "ALERT" else st.info)(msg)

    delays = storage.detection_delays(ev, mk) if not mk.empty else []
    if delays:
        parts = []
        for d in delays:
            word = "restriction" if d["marker"] == "RESTRICTION" else "restoration"
            if d["delay_s"] is None:
                parts.append(f"Operator recorded {word} at {d['marker_elapsed_s']:.1f} s; no {d['detector_event'].lower()} yet.")
            else:
                parts.append(f"Operator recorded {word} at {d['marker_elapsed_s']:.1f} s; "
                             f"{d['detector_event'].lower()} {d['delay_s']:.1f} s later.")
        st.caption(f"Detection delay ({label.lower()} run): " + " ".join(parts))

    ch = chart(rd, ev, mk, run, settings, window)
    if ch is None:
        st.info("No accepted readings in this run yet.")
    else:
        st.altair_chart(ch, width="stretch")

    st.caption(f"Accepted {run['accepted']} · rejected {run['rejected']} · duplicates ignored "
               f"{run['duplicates']} · interruptions {run['interruptions']}")

    t1, t2, t3, t4 = st.tabs(["Events", "Operator markers", "Rejected inputs", "Readings"])
    with t1:
        st.dataframe(ev[["elapsed_s", "kind", "reason", "arrival_utc"]].iloc[::-1],
                     hide_index=True, width="stretch")
    with t2:
        if mk.empty:
            st.caption("No operator markers. Press r (restriction) or n (restored) in the collector terminal.")
        else:
            st.dataframe(mk, hide_index=True, width="stretch")
    with t3:
        rj = storage.rejects(c, run_id)
        if rj.empty:
            st.caption("No rejected or duplicate inputs.")
        else:
            st.dataframe(rj.iloc[::-1], hide_index=True, width="stretch")
    with t4:
        st.dataframe(rd.iloc[::-1].head(300), hide_index=True, width="stretch")


    st.subheader("Export evidence")
    st.caption("Each file contains only the selected run and carries its source label.")
    e1, e2, e3 = st.columns(3)
    e1.download_button("Readings CSV", storage.export_readings_csv(c, run_id),
                       file_name=f"{run_id}_readings.csv", mime="text/csv", key="dl_readings")
    e2.download_button("Events CSV", storage.export_events_csv(c, run_id),
                       file_name=f"{run_id}_events.csv", mime="text/csv", key="dl_events")
    e3.download_button("Replay CSV", storage.export_replay_csv(c, run_id),
                       file_name=f"{run_id}_replay.csv", mime="text/csv", key="dl_replay",
                       help="elapsed_s,pressure_kpa only, starting at 0 s, for collector.py csv --label RECORDED")
    c.close()


live_view(run_id, window)

st.divider()

st.subheader("Run history")
hist = runs[["run_id", "source_label", "status", "source_detail", "accepted", "rejected",
             "duplicates", "interruptions", "alerts", "baseline_kpa", "created_utc"]]
st.dataframe(hist, hide_index=True, width="stretch")
