# SII Meter

Cross-platform (Windows/macOS/Linux) desktop app measuring the Speech Intelligibility Index (ANSI/ASA S3.5-1997
third-octave procedure) in home, outdoor and office environments, with calibration, validity guards and forensic logging.

## Install & run
```
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt                        # Linux GUI also needs: sudo apt install python3-tk libportaudio2
python -m siimeter                 # GUI
python -m siimeter --demo          # headless simulated run (no hardware/display)
python -m unittest discover -s tests   # (or pytest)
```
Data lives in `~/SIIMeter/` (`sessions/<id>/events.jsonl` + read-only WAV snapshots; optional `config.json`, see `config.example.json`).

## Workflow
1. **Hardware & Calibration**: pick the input device (mic class is detected; built-in/Bluetooth are flagged). Calibrate with an acoustic
   calibrator (94/114 dB, 1 kHz) or enter sensitivity + interface full-scale voltage; load a mic frequency-response file. Do not change gain afterwards.
2. **Measurement**: choose environment profile, location/notes, *Auto-configure*, then *Measure SII*:
   `measured` = noise-only capture then speech+noise capture (talker/reference speech at the listener position; noise subtracted per band);
   `standard` = standard S3.5 speech spectrum (selectable vocal effort) vs measured noise.
3. **Band Breakdown**: per-band speech/noise/masking/audibility/contribution. **History**: verify hash chain, export JSON/CSV/report.

## Validity grades
INVALID (clipping, simulated, etc.) / SCREENING (uncalibrated or built-in/Bluetooth/unknown mic) / INDICATIVE / REFERENCE
(calibrated measurement mic + FR file + current calibration + no warnings + **verified tables**).

## Forensic integrity
Append-only per-session `events.jsonl`, each event SHA-256 chained to the previous; analysed audio saved as read-only 32-bit WAV with hashes in the log;
software/algorithm versions, S3.5 table fingerprint, calibration state, host/device IDs and every parameter change are logged. `verify` detects edits/removals.
Note: files are hash-chained, not cryptographically signed or externally timestamped; for evidentiary use add external anchoring.

## Known limitations (read before relying on results)
- **S3.5 tables were transcribed without the standard in hand.** Verify against ANSI/ASA S3.5-1997 (R2007) and supply `SIIMETER_TABLES=/path/tables.json`
  (keys `importance, speech_normal, internal_noise, verified:true`). Until then REFERENCE grade is impossible and a flag is logged.
- Reverberation/time-distortion correction, hearing-threshold input beyond a raw offset array, and other S3.5 vocal-effort spectra are not implemented
  (effort modes shift the normal spectrum by overall level).
- Automation is bounded by physics: orientation checks are inference from level changes you capture (rotate/move the mic as prompted), not sensing;
  OS gain/AGC cannot be controlled or reliably detected; calibration is only valid at the gain used.
- GUI was written for Tkinter/Matplotlib and verified to compile; the headless engine is what the automated tests exercise.
  Smoke-test the GUI on your platform. Real-device capture (`sounddevice`) was not exercised in the build environment (no audio hardware).
