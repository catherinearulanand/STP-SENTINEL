# STP Sentinel: pressure-monitoring prototype

STP Sentinel watches one pressure reading, learns what "normal" looks like, and
reports when pressure moves away from normal for long enough to matter, and when
it comes back. It reports **how far** pressure moved and **for how long**. It
does not say *why*: a cause is only stated where the operator recorded what they
did (for example, "restriction applied at 50 s").

```
 CSV file  ──┐                                     ┌─>  Terminal 1: live text log
             ├─> collector.py ─> detector.py ─> storage.py (SQLite file)
 ESP32 USB ──┘   (input, validation, writes)               │
                                                           └─>  Terminal 2: dashboard.py
                                                                 (browser, read-only)
```

* **collector.py** reads input, rejects bad data, runs the detector and writes to the database. It keeps running if you close or refresh the browser.
* **dashboard.py** only reads the database. Refreshing it never changes or duplicates data.
* The **same detector** is used for the CSV file and the ESP32. Switching to USB changes only the input command.

Every run is labelled:

| Label | Meaning |
|---|---|
| **SIMULATED** | Generated data, such as `fixtures/demo.csv`. Not a physical measurement. |
| **RECORDED** | A CSV captured from real hardware and replayed. |
| **LIVE** | Read from the ESP32 over USB right now. |

> **Status on 4 Dec 2026:** all results so far are **SIMULATED** or come from **synthetic serial messages**. No ESP32 board was available when this was built and tested. See [Test results](#test-results).

---

## 1. One-time setup on Windows

You need about 10 minutes and an internet connection.

### 1.1 Install Python

1. Go to <https://www.python.org/downloads/windows/> and download **Python 3.12** (64-bit installer). Python 3.11 or 3.13 also work.
2. Run the installer. On the first screen **tick "Add python.exe to PATH"**, then click **Install Now**.
3. Open **Command Prompt** (press the Windows key, type `cmd`, press Enter) and check:

```bat
py --version
```

You should see `Python 3.12.x`.

### 1.2 Put the project folder somewhere simple

Copy the `stp-sentinel` folder to **`C:\stp-sentinel`**.
Avoid OneDrive, Desktop or Documents folders that OneDrive syncs: OneDrive can lock the database file while the collector writes to it.

### 1.3 Create the environment and install packages

In Command Prompt:

```bat
cd C:\stp-sentinel
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

After `activate`, the prompt starts with `(.venv)`. **Every new terminal needs**
`cd C:\stp-sentinel` and `.venv\Scripts\activate` before running anything.

### 1.4 Check that everything works

```bat
python -m pytest
```

Expected last line: `63 passed, 1 skipped` (the skipped test needs Linux). If you
see failures, see [Common setup errors](#5-common-setup-errors).

---

## 2. Run the demo with the supplied CSV (no hardware needed)

You need **two Command Prompt windows**, both in `C:\stp-sentinel` with `.venv` activated.

### Terminal 2 first: open the dashboard

```bat
cd C:\stp-sentinel
.venv\Scripts\activate
python -m streamlit run dashboard.py
```

Your browser opens <http://localhost:8501>. With no runs yet it says
**"No runs yet"**. Leave it open; it refreshes by itself every second.
(If Streamlit asks for an email in the terminal, just press Enter.)

### Terminal 1: replay the fixture

```bat
cd C:\stp-sentinel
.venv\Scripts\activate
python collector.py csv fixtures\demo.csv --markers fixtures\demo_markers.csv
```

The replay is paced at one sample per second and takes **70 seconds**.
Add `--speed 2` to play it twice as fast. Detection always uses the time in the
file, so the results are the same at any speed.

### What you should see (SIMULATED)

The fixture is: 12 kPa for 0–39 s, a single 17 kPa spike at 40 s, 12 kPa for
41–49 s, 15 kPa for 50–59 s, 12 kPa for 60–69 s.

| Time | Terminal / dashboard | Why |
|---|---|---|
| 0–29 s | `CALIBRATING` | Collecting 30 readings in known-normal conditions. |
| 29 s | `[CALIBRATED] Baseline fixed at 12.00 kPa` | Median of the 30 readings. |
| 34 s | smoothed values appear | First 5-reading median after calibration. |
| 40 s | raw 17.00 but smooth 12.00, **no alert** | One spike cannot move a 5-reading median. |
| 50 s | `[OPERATOR] RESTRICTION recorded` | From `demo_markers.csv` (a simulated operator note). |
| 52–53 s | `NORMAL (alert 1/3)`, `(alert 2/3)` | Smoothed 15.00 kPa is 3 kPa from baseline. |
| **54 s** | `*** ALERT *** Pressure stayed more than 2 kPa above baseline for 3 smoothed readings` | Third reading in a row. |
| 60 s | `[OPERATOR] RESTORATION recorded` | |
| 62–63 s | `ALERT (clear 1/3)`, `(clear 2/3)` | Smoothed back to 12.00 kPa. |
| **64 s** | `*** RECOVERY *** ... Alert lasted 10.0 s` | Third in-band reading in a row. |
| 69 s | `[RUN_COMPLETE]` and a summary | End of file. |

The summary ends with:

```
Alerts 1, recoveries 1
  Operator RESTRICTION at 50.0 s -> ALERT delay 4.0 s
  Operator RESTORATION at 60.0 s -> RECOVERY delay 4.0 s
```

On the dashboard you see the **SIMULATED** badge, run status, detector state,
data freshness, age of the latest sample, a chart with the baseline, the ±2 kPa
alert lines and ±1 kPa clear lines, a red shaded alert period, and vertical
markers for the alert, the recovery and the operator notes.

### Export the evidence

Below the tables click **Readings CSV** and **Events CSV** (**Replay CSV** is a two-column copy for replaying later).
Each file contains only the selected run and states its label (SIMULATED,
RECORDED or LIVE). Older runs are listed under **Run history**: switch off
**Follow newest run** in the sidebar to pick one.

### Operator markers

While the collector runs, press **R** when a restriction is applied and **N**
when normal flow is restored (on Windows no Enter is needed). These times are
stored separately from the pressure data and are used to measure detection delay.

### Hosted demo (Streamlit Community Cloud)

`streamlit_app.py` is the entry point for a hosted copy. On first load it replays
the SIMULATED `fixtures/demo.csv` (with its operator markers) into a temporary
database, then shows the normal read-only dashboard with a banner saying so. A
hosted link therefore shows **SIMULATED demo data only**: it has no collector,
no ESP32 and no USB feed. To deploy: share.streamlit.io, Create app, repository
`catherinearulanand/STP-SENTINEL`, branch `main`, main file `streamlit_app.py`,
Python 3.12 under Advanced settings. Local use is unchanged: keep running
`dashboard.py` next to `collector.py`.

---

## 3. Live input from the ESP32 over USB

The ESP32 must send **one JSON object per line**:

```json
{"v":1,"device_id":"stp-01","seq":42,"uptime_ms":42000,"pressure_kpa":12.4}
```

Proposed settings, **to confirm with the hardware team**: 115200 baud, one sample
per second, pressure in **kPa**, and whether it is **gauge or absolute** pressure.
`firmware/esp32_stp_sentinel/esp32_stp_sentinel.ino` is an example sender. It has
**not** been compiled or run on a board, and its sensor conversion numbers are placeholders.

### 3.1 Find the COM port

1. Plug in the ESP32 with a **data** USB cable (some cables only charge).
2. In Terminal 1:

```bat
python collector.py ports
```

Example output: `COM5       Silicon Labs CP210x USB to UART Bridge (COM5)`.
You can also open **Device Manager → Ports (COM & LPT)**. Unplug the board and
the port that disappears is the ESP32.

### 3.2 Start live collection

Dashboard in Terminal 2 as before, then in Terminal 1:

```bat
python collector.py serial --port COM5 --baud 115200 --pressure-ref gauge
```

Use your own COM number. Use `--pressure-ref absolute` or leave it out
(stored as `unconfirmed`) until the hardware team confirms. Keep the pipe in
known-normal condition for the first 30 seconds while it calibrates. Press
**Ctrl+C** to stop. A stopped feed shows **DATA STALE** on the dashboard.

Expected live behaviour:

* A few `[REJECTED] malformed JSON` lines right after connecting are normal: the ESP32 prints boot messages when the port opens and resets it.
* Unplugging the cable: after 3 s the dashboard shows **DATA STALE**; the collector retries every 2 s and records `Serial port reconnected` when the board returns.
* A board reset or skipped packet is recorded as an `INTERRUPTION`. Calibration and alert counting restart from fresh readings; an open alert stays open until fresh readings confirm recovery.

### 3.3 Replay a recorded run

On the dashboard, select the LIVE run and click **Replay CSV**. It contains only
`elapsed_s,pressure_kpa`, starting at 0 s. Save it as for example `fixtures\trial1.csv`, then:

```bat
python collector.py csv fixtures\trial1.csv --label RECORDED
```

---

## 4. Detector rules and settings

| Step | Rule (default, a SIMULATION setting) | Option |
|---|---|---|
| Calibrate | Median of 30 consecutive valid readings becomes the run baseline. A gap restarts calibration. | `--calibration-samples` |
| Smooth | Median of the latest 5 consecutive valid readings. | `--smoothing-window` |
| Alert | 3 smoothed readings in a row **more than** 2 kPa from baseline, above or below. Exactly 2.00 kPa does not count. | `--alert-kpa`, `--alert-count` |
| Recover | 3 smoothed readings in a row **within** 1 kPa, inclusive. Exactly 1.00 kPa counts. | `--clear-kpa`, `--clear-count` |
| Reset | A pending count goes back to 0 as soon as its condition fails. | |
| Stale | More than 3 s without valid pressure → **DATA STALE**; smoothing and counts reset; an open alert stays open. | `--stale-after` |
| Gap | Readings more than 1.5 s apart are not consecutive. | `--max-gap` |

**These thresholds are for the simulation.** Choose physical thresholds only
after comparing real normal runs with real restriction runs.

Input checks: rows or lines with malformed JSON, missing pressure, text instead
of a number, NaN or Infinity are rejected, counted and listed with the reason in
the dashboard's **Rejected inputs** tab. Zero (and negative gauge) pressure is valid.
Duplicate packets are ignored and counted.

Database: `data\stp_sentinel.db` (created automatically). Every launch creates
a new run ID; nothing is overwritten.

---

## 5. Common setup errors

| Message | Fix |
|---|---|
| `'py' is not recognized` or `'python' is not recognized` | Reinstall Python and tick **Add python.exe to PATH**, then open a new Command Prompt. |
| `No module named streamlit` / `serial` / `pandas` | You forgot `.venv\Scripts\activate`, or `pip install -r requirements.txt` failed. Activate and install again. |
| `'streamlit' is not recognized` | Use `python -m streamlit run dashboard.py`. |
| PowerShell: `running scripts is disabled on this system` | Use **Command Prompt** instead, or run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once in PowerShell. |
| `CSV problem: ... first line must be 'elapsed_s,pressure_kpa'` | The CSV needs that exact header and `elapsed_s` must start at 0. |
| `Cannot open COM5: could not open port 'COM5': PermissionError(13, 'Access is denied.')` | Another program has the port. Close Arduino IDE Serial Monitor, PuTTY or another collector. |
| `could not open port 'COM5': FileNotFoundError` | Wrong COM number or board unplugged. Run `python collector.py ports`. |
| No COM port appears | Try another (data) cable, or install the USB driver: CP210x (Silicon Labs) or CH340 (WCH), depending on the chip printed on the board. |
| Only `[REJECTED] not valid UTF-8` lines | Baud rate mismatch. Make the board and `--baud` the same (115200). |
| Dashboard says `No runs yet` while the collector runs | Both must use the same database. Run both from `C:\stp-sentinel` and don't pass `--db` to only one of them. |
| `database is locked` | Move the folder out of OneDrive (see 1.2). |
| Windows Firewall asks about Python | Click **Cancel** or allow on private networks; the dashboard works on `localhost` either way. |
| Port 8501 in use | Close the old dashboard window or run `python -m streamlit run dashboard.py --server.port 8502`. |

---

## 6. Five-minute demo script

**Before the audience arrives:** open both terminals, activate `.venv` in each,
start the dashboard, and run `python -m pytest` once so the passing line is on screen.

| Time | Say | Do |
|---|---|---|
| 0:00–0:40 | "We want to know if a controlled restriction makes a pressure change we can tell apart from ordinary fluctuations. We measure deviation and duration; we only name a cause when the operator recorded one." | Show the architecture diagram above. |
| 0:40–1:00 | "This run is SIMULATED, labelled on every screen and export. No physical result is claimed yet." | Start the replay with `--speed 2` (35 s). |
| 1:00–1:30 | "First it calibrates: the baseline is the median of 30 normal readings." | Point at CALIBRATING, then *Baseline 12.00 kPa*. |
| 1:30–1:50 | "Here is a one-second spike to 17 kPa. No alert: a 5-reading median ignores a single spike." | Point at the grey spike at 40 s. |
| 1:50–2:30 | "Now the operator applies the restriction. Pressure sits 3 kPa above baseline; after three smoothed readings the alert opens, 4 s after the operator's note." | Point at the purple marker, red line and the explanation text. |
| 2:30–3:00 | "Flow restored. After three readings within 1 kPa the alert clears. It lasted 10 s." | Point at the green recovery line. |
| 3:00–3:30 | "If data stops, the screen says so." | Optional: run it again and press Ctrl+C mid-run; show the warning. |
| 3:30–4:10 | "Everything is saved locally, and we can export only this run as evidence." | Click **Readings CSV** and **Events CSV**; open one in Excel. |
| 4:10–5:00 | "For the hardware, only the input changes: `collector.py serial --port COM5`. Next steps: confirm sensor units and gauge or absolute, record real normal and restriction runs, then set physical thresholds." | Show the serial command and the test summary. |

---

## 7. Files

| File | Purpose |
|---|---|
| `collector.py` | Command line: CSV replay, serial input, operator keys, writes |
| `detector.py` | Calibration, smoothing, alert/recovery, freshness (no I/O) |
| `inputs.py` | CSV and serial-line validation, duplicate/gap/restart tracking |
| `storage.py` | SQLite schema, writes, read-only queries, exports |
| `dashboard.py` | Streamlit operator view (read-only) |
| `streamlit_app.py` | Hosted demo entry: replays the SIMULATED fixture, then runs the dashboard |
| `fixtures/demo.csv` | SIMULATED demo data; `make_demo_fixture.py` regenerates it |
| `fixtures/demo_markers.csv` | SIMULATED operator notes for the demo |
| `firmware/esp32_stp_sentinel/` | Example ESP32 sender (untested) |
| `tests/` | Automated tests (`python -m pytest`) |
| `TEST_REPORT.md` | Results of the last full test run and CSV demo |

## Test results

See `TEST_REPORT.md`. Summary: the automated tests and the complete CSV
demonstration passed on Linux with Python 3.13. All data was SIMULATED or
synthetic serial messages. **No physical ESP32 board or pressure sensor was
available, so there are no physical validation results yet.** The Windows
commands above have not been run on a Windows machine by the author of this build.
