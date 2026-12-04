"""UI blueprint layer: screen map, layout grids/proportions, visual states and navigation.
The GUI is *built from* these specifications; docs/UI_BLUEPRINTS.md shows the same layouts as wireframes."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Region:
    id: str; kind: str; row: int; col: int; rowspan: int = 1; colspan: int = 1; purpose: str = ""

@dataclass(frozen=True)
class Screen:
    id: str; title: str; hotkey: str; row_weights: tuple; col_weights: tuple; min_size: tuple
    regions: tuple; resize_rule: str

SCREENS = {
 "measure": Screen("measure", "Measurement & Telemetry", "Ctrl+1", (0, 1, 0), (2, 5, 3), (1100, 680), (
    Region("profile_bar", "toolbar", 0, 0, 1, 3, "environment profile, device, location/notes, start/stop monitoring"),
    Region("setup_status", "status_text", 1, 0, 1, 1, "automated orientation / parameter status and guidance"),
    Region("live_plots", "plot", 1, 1, 1, 1, "live waveform (top 40%) and 1/3-octave spectrum (bottom 60%)"),
    Region("meters", "meters", 1, 2, 1, 1, "level meter, peak/RMS, clipping/overload, primary SII display, validity grade"),
    Region("action_bar", "toolbar", 2, 0, 1, 3, "auto-configure, mode/effort, durations, measure SII, progress")),
    "plots take all spare width/height; side panels keep fixed minimum width (260 px / 300 px)"),
 "hardware": Screen("hardware", "Hardware & Calibration", "Ctrl+2", (1, 1, 1), (1, 1), (1000, 640), (
    Region("host_panel", "info", 0, 0, 1, 1, "host model, OS, python, audio API"),
    Region("device_panel", "info", 0, 1, 1, 1, "device selector, sample rates, microphone class badge + override"),
    Region("calibration_panel", "workflow", 1, 0, 1, 1, "sensitivity entry, FR file loader, reference-tone calibration, status"),
    Region("orientation_panel", "workflow", 1, 1, 1, 1, "guided wind/handling, axis (0/90 deg) and distance (1 m/2 m) checks"),
    Region("validity_panel", "warnings", 2, 0, 1, 2, "validity caveats and warnings (never hidden)")),
    "two equal columns; validity panel spans full width and grows with window height"),
 "bands": Screen("bands", "Band Breakdown & Diagnostics", "Ctrl+3", (3, 2), (3, 2), (1000, 640), (
    Region("band_plot", "plot", 0, 0, 1, 1, "per-band speech, noise, masking/threshold D, and contribution bars"),
    Region("band_table", "table", 0, 1, 1, 1, "f, I, speech, noise, SNR, K, L, contribution"),
    Region("stability_panel", "metrics", 1, 0, 1, 1, "SNR, noise-floor stability, peak/RMS, overload counts, flags"),
    Region("adjust_log", "log", 1, 1, 1, 1, "automatic parameter-adjustment log")),
    "plot gets 60% width / 60% height; table and logs scroll"),
 "history": Screen("history", "Session History & Forensic Export", "Ctrl+4", (0, 1, 0), (3, 2), (1000, 640), (
    Region("filter_bar", "toolbar", 0, 0, 1, 2, "search text, environment, grade filters"),
    Region("session_table", "table", 1, 0, 1, 1, "past sessions (sortable)"),
    Region("provenance_view", "text", 1, 1, 1, 1, "audit/provenance inspector, integrity verification result"),
    Region("export_bar", "toolbar", 2, 0, 1, 2, "verify integrity, export JSON / CSV / report")),
    "table 60% / inspector 40%; export bar pinned to bottom"),
}

STATES = {  # visual states: banner text/colour and which actions are enabled
 "idle": {"banner": "Idle - ready", "color": "#34495e", "enabled": ("start", "calibrate", "measure")},
 "calibrating": {"banner": "Calibrating - keep source steady", "color": "#2471a3", "enabled": ("abort",)},
 "measuring": {"banner": "Measuring - do not move the microphone", "color": "#1e8449", "enabled": ("abort",)},
 "warning": {"banner": "Warning / fault - inspect validity flags", "color": "#b9770e", "enabled": ("start", "calibrate", "measure", "review")},
 "review": {"banner": "Review - result ready", "color": "#6c3483", "enabled": ("start", "calibrate", "measure", "export")},
}
TRANSITIONS = {"idle": ("calibrating", "measuring"), "calibrating": ("idle", "warning"), "measuring": ("review", "warning"),
               "warning": ("idle", "calibrating", "measuring"), "review": ("idle", "calibrating", "measuring")}
NAVIGATION = {"measure": ("hardware", "bands", "history"), "hardware": ("measure", "bands", "history"),
              "bands": ("measure", "hardware", "history"), "history": ("measure", "hardware", "bands")}

REQUIRED_ELEMENTS = {  # acceptance checklist, verified by tests
 "measure": ["meters", "live_plots", "profile_bar", "setup_status"],
 "hardware": ["host_panel", "device_panel", "calibration_panel", "validity_panel", "orientation_panel"],
 "bands": ["band_plot", "band_table", "stability_panel", "adjust_log"],
 "history": ["filter_bar", "session_table", "provenance_view", "export_bar"]}

def validate():
    errs = []
    for sid, req in REQUIRED_ELEMENTS.items():
        ids = {r.id for r in SCREENS[sid].regions}
        errs += [f"{sid}: missing {m}" for m in req if m not in ids]
    for s in SCREENS.values():
        for r in s.regions:
            if r.row + r.rowspan > len(s.row_weights) or r.col + r.colspan > len(s.col_weights):
                errs.append(f"{s.id}.{r.id} outside grid")
    for st in STATES:
        if st not in TRANSITIONS: errs.append(f"state {st} lacks transitions")
    return errs
