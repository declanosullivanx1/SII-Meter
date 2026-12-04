"""Calibration: sensitivity, reference tone (acoustic calibrator), frequency-response files."""
import hashlib, re, time
from dataclasses import dataclass, field, asdict
import numpy as np
from . import dsp

REF_PRESSURE = 20e-6

def offset_from_sensitivity(sens_mv_pa, fullscale_vpeak):
    """SPL = dBFS_rms + offset, from mic sensitivity (mV/Pa) and interface full-scale input (V peak at the chosen gain)."""
    return float(20 * np.log10(fullscale_vpeak / ((sens_mv_pa / 1000.0) * REF_PRESSURE)))

def generate_tone(fs, freq=1000.0, seconds=5.0, level_dbfs_rms=-20.0):
    t = np.arange(int(fs * seconds)) / fs
    return (np.sqrt(2) * 10 ** (level_dbfs_rms / 20)) * np.sin(2 * np.pi * freq * t)

def load_fr_file(path):
    """Parse 'freq, dB' text/CSV (common measurement-mic format). '#', '*' and quoted header lines are skipped;
    a 'Sens Factor =-1.378dB' header (miniDSP style) is recorded but not applied."""
    freqs, dbs, header = [], [], {}
    raw = __import__("pathlib").Path(path).read_bytes()
    for line in raw.decode("utf-8", "ignore").splitlines():
        m = re.search(r"Sens Factor\s*=\s*(-?[\d.]+)", line)
        if m:
            header["sens_factor_db"] = float(m.group(1))
        parts = re.split(r"[,\t; ]+", line.strip())
        try:
            f, d = float(parts[0]), float(parts[1])
            freqs.append(f); dbs.append(d)
        except (ValueError, IndexError):
            continue
    if len(freqs) < 3:
        raise ValueError("no usable frequency-response rows found")
    o = np.argsort(freqs)
    return np.array(freqs)[o], np.array(dbs)[o], hashlib.sha256(raw).hexdigest(), header

@dataclass
class CalibrationProfile:
    method: str = "none"                # none | sensitivity | reference_tone
    spl_offset_db: float = None
    sensitivity_mv_pa: float = None
    fullscale_vpeak: float = None
    ref_level_db: float = None
    ref_freq_hz: float = None
    calibrator: str = ""
    fr_freqs: list = field(default_factory=list)
    fr_db: list = field(default_factory=list)
    fr_file: str = ""
    fr_sha256: str = ""
    fr_header: dict = field(default_factory=dict)
    device_name: str = ""
    sample_rate: int = 0
    gain_note: str = ""                 # operator-confirmed gain setting (calibration valid only at this gain)
    created_utc: float = 0.0
    max_age_hours: float = 24.0
    checks: dict = field(default_factory=dict)

    def fr_corr_for(self, freqs):
        if not self.fr_freqs:
            return None
        return np.interp(np.log10(freqs), np.log10(self.fr_freqs), self.fr_db)

    def status(self, device_name=None, fs=None, now=None):
        reasons = []
        if self.spl_offset_db is None:
            return False, ["No absolute level calibration (sensitivity or reference tone)."]
        now = time.time() if now is None else now
        if self.created_utc and (now - self.created_utc) / 3600 > self.max_age_hours:
            reasons.append("Calibration older than %.0f h - repeat before/after the session." % self.max_age_hours)
        if device_name and self.device_name and device_name != self.device_name:
            reasons.append("Calibration was made on a different input device.")
        if fs and self.sample_rate and fs != self.sample_rate:
            reasons.append("Sample rate differs from calibration.")
        return (not reasons), reasons

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**d)

def calibrate_from_tone(x, fs, ref_level_db=94.0, ref_freq=1000.0, fr_corr_at_ref_db=0.0, tone_stability_db=0.25):
    """Derive SPL offset from an acoustic calibrator recording. Returns (offset_db or None, checks dict, problems)."""
    x = np.asarray(x, float)
    nfft = dsp.choose_nfft(fs)
    P, f = dsp._frame_power(x, fs, nfft, int(0.25 * fs))
    peak_f = f[np.argmax(P.mean(axis=0))]
    m = (f >= ref_freq * 0.95) & (f <= ref_freq * 1.05)
    tone = P[:, m].sum(axis=1)
    resid = P.sum(axis=1) - tone
    tone_db = dsp._db(tone)
    mean_tone_db = float(dsp._db(np.mean(tone)))
    ratio = float(10 * np.log10(np.mean(tone) / max(np.mean(resid), 1e-300)))
    checks = {"peak_freq_hz": float(peak_f), "tone_dbfs": mean_tone_db, "tone_to_residual_db": ratio,
              "tone_frame_std_db": float(np.std(tone_db)), "clip_count": int(np.sum(np.abs(x) >= 0.999))}
    problems = []
    if abs(peak_f - ref_freq) > 0.05 * ref_freq:
        problems.append(f"Dominant tone at {peak_f:.0f} Hz, expected {ref_freq:.0f} Hz - is the calibrator attached and on?")
    if ratio < 20:
        problems.append(f"Tone only {ratio:.1f} dB above background (need >= 20 dB): reduce ambient noise or seal the coupler.")
    if checks["tone_frame_std_db"] > tone_stability_db:
        problems.append("Tone level unstable during recording; keep calibrator steady.")
    if checks["clip_count"]:
        problems.append("Clipping during calibration; reduce input gain.")
    if mean_tone_db > -3:
        problems.append("Calibrator tone near full scale; reduce gain for headroom.")
    if mean_tone_db < -70:
        problems.append("Calibrator tone very weak; check coupling and increase gain.")
    if problems:
        return None, checks, problems
    return float(ref_level_db - (mean_tone_db - fr_corr_at_ref_db)), checks, []
