# UI Blueprints (source of truth: `siimeter/ui_blueprint.py`)

The GUI builds its grids from the blueprint; weights below are the grid proportions.
Navigation: tabs + Ctrl+1..4, every screen reachable from every other. Persistent bottom banner shows the visual state.

## Visual states (banner colour / enabled actions)
| State | Banner | Enabled |
|---|---|---|
| idle (slate) | Idle - ready | monitor, calibrate, measure |
| calibrating (blue) | Calibrating - keep source steady | none (capture running) |
| measuring (green) | Measuring - do not move the microphone | none |
| warning (amber) | Warning / fault - inspect validity flags | all + review |
| review (purple) | Review - result ready | all + export |

Transitions: idle->calibrating/measuring; calibrating->idle/warning; measuring->review/warning; warning/review->idle/calibrating/measuring.

## 1. Measurement & Telemetry  (cols 2:5:3, rows 0:1:0, min 1100x680)
```
+----------------------------------------------------------------------------+
| PROFILE BAR: [Environment v] [Device v] Location [____] Notes [____] [Start]|
+-------------+-------------------------------------------+------------------+
| SETUP STATUS| LIVE PLOTS                                | METERS           |
| orientation | +---------------------------------------+ | [=====level====] |
| params,     | | waveform  (40%)                       | | peak | rms | LAeq|
| guidance,   | +---------------------------------------+ | [ NO CLIP ]      |
| warnings    | | 1/3-octave spectrum 160-8k (60%)      | |   SII 0.87       |
|             | +---------------------------------------+ | rating / SNR     |
|             |                                           | [Validity: GRADE]|
|             |                                           | live estimate    |
+-------------+-------------------------------------------+------------------+
| ACTION BAR: [Auto-configure][mode v][effort v] Noise s Speech s [Measure SII] progress |
+----------------------------------------------------------------------------+
```
Resize: plots take spare space; side panels keep min width.

## 2. Hardware & Calibration  (cols 1:1, rows 1:1:1)
```
+--------------------------+--------------------------------+
| HOST PANEL               | DEVICE PANEL                   |
| model, OS, python        | device, API, rates, [MIC BADGE]|
|                          | class override                 |
+--------------------------+--------------------------------+
| CALIBRATION PANEL        | ORIENTATION PANEL              |
| sensitivity, FS volts,   | [Wind/handling check]          |
| FR file, calibrator      | [Axis 0 deg][Axis 90 deg]      |
| level/Hz, [Run cal]      | [Dist near][Dist far] + advice |
| status line              |                                |
+--------------------------+--------------------------------+
| VALIDITY PANEL (full width): caveats + warnings list      |
+-----------------------------------------------------------+
```

## 3. Band Breakdown & Diagnostics  (cols 3:2, rows 3:2)
```
+-------------------------------+----------------------+
| BAND PLOT: speech, noise,     | BAND TABLE           |
| masking D, contribution bars  | Hz I spch noise SNR K L contrib |
+-------------------------------+----------------------+
| STABILITY: SII, SNR, LAeq,    | ADJUSTMENT LOG       |
| noise std, spikes, overloads  | auto-parameter/cal   |
+-------------------------------+----------------------+
```

## 4. Session History & Forensic Export  (cols 3:2, rows 0:1:0)
```
+-----------------------------------------------------------+
| FILTER BAR: Search [____] [Env v] [Grade v] [Apply]       |
+-------------------------------+---------------------------+
| SESSION TABLE (sortable)      | PROVENANCE INSPECTOR      |
+-------------------------------+---------------------------+
| EXPORT BAR: [Verify integrity][JSON][CSV][Report]         |
+-----------------------------------------------------------+
```
