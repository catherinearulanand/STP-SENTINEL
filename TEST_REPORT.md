# STP Sentinel test report

Run on 4 Dec 2026, Linux container, Python 3.13.18, streamlit 1.68.0, pandas 3.0.5, pyserial 3.5.

## Hardware availability

**No ESP32 board or pressure sensor was available.** Every result below is SIMULATED (the CSV fixture) or uses SYNTHETIC serial messages (a fake port object and a Linux pseudo-terminal opened through real pyserial). There are **no physical validation results**. The Windows instructions were checked for package availability (all pinned packages have Python 3.12 Windows wheels) but were not run on a Windows machine.

## Automated tests: 64 passed, 0 failed

On Windows expect 63 passed, 1 skipped (the pseudo-terminal test is Linux-only).

```
tests/test_csv_input.py::test_rows_validated_and_rejections_explained PASSED
tests/test_csv_input.py::test_file_level_errors[time,p\n0,12\n-first line] PASSED
tests/test_csv_input.py::test_file_level_errors[elapsed_s,pressure_kpa\n1,12\n-start at 0] PASSED
tests/test_csv_input.py::test_missing_file_is_clear_error PASSED
tests/test_csv_input.py::test_gap_in_file_time_marks_stale_and_run_completes PASSED
tests/test_csv_input.py::test_rejected_rows_are_counted_in_run PASSED
tests/test_detector_rules.py::test_alert_boundary_exactly_2_kpa_never_alerts PASSED
tests/test_detector_rules.py::test_just_over_2_kpa_alerts PASSED
tests/test_detector_rules.py::test_clear_boundary_exactly_1_kpa_is_inclusive PASSED
tests/test_detector_rules.py::test_hysteresis_band_does_not_clear PASSED
tests/test_detector_rules.py::test_downward_deviation_alerts_and_recovers PASSED
tests/test_detector_rules.py::test_pending_count_resets_when_condition_fails PASSED
tests/test_detector_rules.py::test_zero_is_a_valid_pressure PASSED
tests/test_detector_rules.py::test_non_finite_values_refused_by_detector PASSED
tests/test_detector_rules.py::test_stale_after_more_than_3_s_preserves_open_alert_and_resets_counts PASSED
tests/test_detector_rules.py::test_interruption_during_open_alert_cannot_create_recovery PASSED
tests/test_detector_rules.py::test_time_gap_in_file_breaks_consecutive_evidence PASSED
tests/test_detector_rules.py::test_calibration_restarts_after_gap PASSED
tests/test_detector_rules.py::test_settings_are_adjustable PASSED
tests/test_stage1_csv_regression.py::test_fixture_file_matches_specification PASSED
tests/test_stage1_csv_regression.py::test_detector_alone_gives_exact_outcomes PASSED
tests/test_stage1_csv_regression.py::test_isolated_spike_at_40_causes_no_alert PASSED
tests/test_stage1_csv_regression.py::test_terminal_replay_end_to_end PASSED
tests/test_stage1_csv_regression.py::test_paced_playback_uses_file_time PASSED
tests/test_stage2_storage_dashboard.py::test_each_launch_gets_fresh_run_id_and_metadata PASSED
tests/test_stage2_storage_dashboard.py::test_dashboard_connection_is_read_only PASSED
tests/test_stage2_storage_dashboard.py::test_exports_contain_only_selected_run PASSED
tests/test_stage2_storage_dashboard.py::test_detection_delay_uses_common_elapsed_scale PASSED
tests/test_stage2_storage_dashboard.py::test_dashboard_empty_state PASSED
tests/test_stage2_storage_dashboard.py::test_reopening_dashboard_preserves_history_without_duplicates PASSED
tests/test_stage2_storage_dashboard.py::test_dashboard_shows_selected_run_details PASSED
tests/test_stage2_storage_dashboard.py::test_stopped_live_feed_is_visibly_stale PASSED
tests/test_stage2_storage_dashboard.py::test_replay_export_round_trips_as_recorded_run PASSED
tests/test_stage3_serial.py::test_parses_contract_example PASSED
tests/test_stage3_serial.py::test_zero_and_negative_pressure_are_valid PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[ets Jun  8 2016 00:22:57-malformed JSON] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,-malformed JSON] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[[1,2,3]-not an object] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1}-missing pressure] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":null}-missing pressure] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":"12.4"}-not a number] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":true}-not a number] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":NaN}-not finite] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":Infinity}-not finite] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":-Infinity}-not finite] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":1e999}-not finite] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":2,"device_id":"stp-01","seq":1,"uptime_ms":1,"pressure_kpa":1}-unsupported protocol] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"seq":1,"uptime_ms":1,"pressure_kpa":1}-device_id] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","uptime_ms":1,"pressure_kpa":1}-seq] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":-1,"uptime_ms":1,"pressure_kpa":1}-seq] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{"v":1,"device_id":"stp-01","seq":1,"uptime_ms":1.5,"pressure_kpa":1}-uptime_ms] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[\xff\xfe\x00garbage-UTF-8] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[-empty] PASSED
tests/test_stage3_serial.py::test_rejects_bad_lines_with_reason[{xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx}-longer than] PASSED
tests/test_stage3_serial.py::test_line_buffer_handles_partial_reads PASSED
tests/test_stage3_serial.py::test_sequence_tracker PASSED
tests/test_stage3_serial.py::test_serial_clock_follows_device_time_and_never_goes_back PASSED
tests/test_stage3_serial.py::test_live_fixture_shape_gives_same_outcomes_as_csv PASSED
tests/test_stage3_serial.py::test_malformed_and_duplicates_counted_and_ignored PASSED
tests/test_stage3_serial.py::test_gap_restart_and_reconnect_interrupt_evidence PASSED
tests/test_stage3_serial.py::test_interruption_during_open_alert_cannot_recover PASSED
tests/test_stage3_serial.py::test_silence_marks_data_stale_and_keeps_alert PASSED
tests/test_stage3_serial.py::test_missing_port_keeps_retrying_and_goes_stale PASSED
tests/test_stage3_serial.py::test_real_pyserial_over_pseudo_terminal PASSED
============================= 64 passed in 17.63s ==============================
```

| Stage | File | What it proves |
|---|---|---|
| 1 | test_stage1_csv_regression.py | Fixture matches the spec; spike at 40 s gives no alert; exactly one ALERT at 54 s and one RECOVERY at 64 s (detector alone, fast replay, paced replay); detection delay 4.0 s from the simulated markers. |
| 1 | test_detector_rules.py | Exactly 2.00 kPa never alerts, 2.01 does; exactly 1.00 kPa clears (above and below); hysteresis band; downward deviation; pending-count reset; zero valid; NaN/Inf refused; stale after >3 s keeps the open alert and resets counts; interruption during an open alert cannot create recovery; gaps restart calibration; adjustable settings. |
| 1 | test_csv_input.py | Missing, non-numeric, non-finite and non-increasing rows rejected with reasons and counted; header and start-at-zero errors; file-time gap marks DATA STALE then fresh; run marked COMPLETE at end of file. |
| 2 | test_stage2_storage_dashboard.py | Fresh run ID per launch with source, units, settings, baseline; dashboard opens read-only; opening/refreshing it 3x changes nothing (110 readings before and after); exports contain only the selected run; replay export round-trips as RECORDED with the same 54 s / 64 s outcomes; empty state; stopped live feed shows DATA STALE. |
| 3 | test_stage3_serial.py | Contract example parses; 19 malformed-line cases rejected with reasons; zero and negative pressure valid; split reads reassembled; duplicates ignored and counted; skipped sequence, board restart, reconnect and device change interrupt evidence; same fixture profile over serial gives CALIBRATED 29 s, ALERT 54 s, RECOVERY 64 s; interruption during an open alert cannot recover; silence gives DATA STALE with alert kept; missing port retries; real pyserial over a pseudo-terminal. |

## Complete CSV demonstration (SIMULATED)

Command: `python collector.py csv fixtures/demo.csv --markers fixtures/demo_markers.csv --speed 10` with the dashboard open in a second process. A full 1x paced run (70 s) was also watched in the dashboard, including a browser reload mid-run (collection continued). Screenshots are in `docs/`.

```
Run 20261204-085917-070f  [SIMULATED]  CSV fixtures/demo.csv  (paced x10, 70 lines)
t=   29.0 s  raw  12.00  smooth    -    dev    -    NORMAL
  t=   29.0 s  [CALIBRATED] Baseline fixed at 12.00 kPa (median of 30 readings, 0.0-29.0 s).
t=   30.0 s  raw  12.00  smooth    -    dev    -    NORMAL
t=   31.0 s  raw  12.00  smooth    -    dev    -    NORMAL
t=   32.0 s  raw  12.00  smooth    -    dev    -    NORMAL
t=   33.0 s  raw  12.00  smooth    -    dev    -    NORMAL
t=   40.0 s  raw  17.00  smooth  12.00  dev  +0.00  NORMAL
  t=   50.0 s  [OPERATOR] RESTRICTION recorded (file): SIMULATED operator marker: restriction applied in fixture
t=   50.0 s  raw  15.00  smooth  12.00  dev  +0.00  NORMAL
t=   51.0 s  raw  15.00  smooth  12.00  dev  +0.00  NORMAL
t=   52.0 s  raw  15.00  smooth  15.00  dev  +3.00  NORMAL (alert 1/3)
t=   53.0 s  raw  15.00  smooth  15.00  dev  +3.00  NORMAL (alert 2/3)
t=   54.0 s  raw  15.00  smooth  15.00  dev  +3.00  ALERT (clear 0/3)
  t=   54.0 s  *** ALERT *** Pressure stayed more than 2 kPa above baseline for 3 smoothed readings (smoothed 15.00 kPa, deviation +3.00 kPa).
t=   55.0 s  raw  15.00  smooth  15.00  dev  +3.00  ALERT (clear 0/3)
t=   56.0 s  raw  15.00  smooth  15.00  dev  +3.00  ALERT (clear 0/3)
t=   57.0 s  raw  15.00  smooth  15.00  dev  +3.00  ALERT (clear 0/3)
t=   58.0 s  raw  15.00  smooth  15.00  dev  +3.00  ALERT (clear 0/3)
t=   59.0 s  raw  15.00  smooth  15.00  dev  +3.00  ALERT (clear 0/3)
  t=   60.0 s  [OPERATOR] RESTORATION recorded (file): SIMULATED operator marker: normal flow restored in fixture
t=   60.0 s  raw  12.00  smooth  15.00  dev  +3.00  ALERT (clear 0/3)
t=   61.0 s  raw  12.00  smooth  15.00  dev  +3.00  ALERT (clear 0/3)
t=   62.0 s  raw  12.00  smooth  12.00  dev  +0.00  ALERT (clear 1/3)
t=   63.0 s  raw  12.00  smooth  12.00  dev  +0.00  ALERT (clear 2/3)
t=   64.0 s  raw  12.00  smooth  12.00  dev  +0.00  NORMAL
  t=   64.0 s  *** RECOVERY *** Pressure returned within 1 kPa of baseline for 3 smoothed readings. Alert lasted 10.0 s (opened 54.0 s); largest smoothed deviation +3.00 kPa.
  t=   69.0 s  [RUN_COMPLETE] End of file reached; run complete.

======================================================================
Run 20261204-085917-070f  status COMPLETE
Accepted 70, rejected 0, duplicates ignored 0, interruptions 0
Baseline 12.00 kPa
Alerts 1, recoveries 1
  ALERT    at 54.0 s: Pressure stayed more than 2 kPa above baseline for 3 smoothed readings (smoothed 15.00 kPa, deviation +3.00 kPa).
  RECOVERY at 64.0 s: Pressure returned within 1 kPa of baseline for 3 smoothed readings. Alert lasted 10.0 s (opened 54.0 s); largest smoothed deviation +3.00 kPa.
  Operator RESTRICTION at 50.0 s -> ALERT delay 4.0 s
  Operator RESTORATION at 60.0 s -> RECOVERY delay 4.0 s
======================================================================
```

(Routine lines for 0-28 s, 34-39 s, 41-49 s and 65-69 s trimmed.)

## Synthetic serial check with the dashboard

A script wrote contract-format JSON lines (downward step 12 to 9.5 kPa) into a Linux pseudo-terminal; the collector read it with `collector.py serial --port /dev/pts/0`, opened a 'below baseline' alert, and was then killed. The dashboard showed **DATA STALE** with the alert still open (`docs/dashboard_stale_feed_SYNTHETIC_SERIAL.png`). This is synthetic input, not a board.
