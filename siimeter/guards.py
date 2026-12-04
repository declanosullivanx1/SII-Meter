"""Validity guards, orientation/positioning checks and automatic parameter selection."""
from dataclasses import dataclass, asdict
import numpy as np
from . import dsp, sii_tables as T

@dataclass
class Flag:
    code: str
    severity: str   # info | warn | fault
    message: str
    def to_dict(self):
        return asdict(self)

GRADES = ("INVALID", "SCREENING", "INDICATIVE", "REFERENCE")

def evaluate(noise, speech, calib, mic, profile, device_name, simulated=False, speech_mode="measured", low_margin_bands=0):
    """noise/speech: BandAnalysis (speech may be None). Returns (flags, grade)."""
    flags = []
    add = lambda c, s, m: flags.append(Flag(c, s, m))
    if simulated:
        add("SIMULATED", "fault", "Simulated source - not a real acoustic measurement.")
    for tag, a in (("noise", noise), ("speech", speech)):
        if a is None:
            continue
        if a.clip_count > 0:
            add("CLIPPING", "fault", f"{a.clip_count} clipped samples in {tag} recording - reading invalid; lower gain.")
        elif a.peak_dbfs > -3:
            add("NEAR_CLIP", "warn", f"{tag} peak {a.peak_dbfs:.1f} dBFS leaves <3 dB headroom.")
    if noise.rms_dbfs < -80:
        add("LOW_LEVEL", "warn", f"Noise recording at {noise.rms_dbfs:.0f} dBFS is near converter/mic self-noise; noise floor may be overstated.")
    st = noise.stability()
    if st["spike_frames"] and st["p95_minus_median_db"] > profile.spike_db:
        add("NOISE_SPIKE", "warn", f"{st['spike_frames']} noise frame(s) >{profile.spike_db:.0f} dB above median (transient event).")
    if st["std_db"] > profile.stability_std_db:
        add("NOISE_UNSTABLE", "warn", f"Noise floor unstable (std {st['std_db']:.1f} dB); consider a longer measurement.")
    mid = 10 * np.log10(np.mean(10 ** (noise.mean_levels[2:7] / 10)))
    lf = 10 * np.log10(np.mean(10 ** (noise.frame_lf_db / 10)))
    if lf - mid > profile.wind_lf_margin_db:
        add("WIND_OR_HANDLING", "warn", f"Excess 20-100 Hz energy (+{lf - mid:.0f} dB vs 250-630 Hz): wind turbulence, handling or mounting rumble likely.")
    if speech is not None:
        snr = float(10 * np.log10(np.mean(10 ** (speech.mean_levels / 10))) - 10 * np.log10(np.mean(10 ** (noise.mean_levels / 10))))
        if snr < profile.min_snr_db:
            add("LOW_SNR", "warn", f"Broadband speech+noise only {snr:.1f} dB above noise (< {profile.min_snr_db} dB).")
    if low_margin_bands:
        add("LOW_SPEECH_MARGIN", "warn", f"{low_margin_bands} band(s) with <3 dB speech margin; speech estimate uncertain there.")
    if speech_mode == "standard":
        add("ASSUMED_SPEECH", "info", "Speech levels are the standard S3.5 spectrum, not measured - this is a noise-based estimate.")
    if noise.fs < 22050:
        add("SAMPLE_RATE_LOW", "fault", "Sample rate too low to cover the 8 kHz band.")
    elif noise.fs < 32000:
        add("SAMPLE_RATE_MARGINAL", "warn", "Sample rate < 32 kHz leaves little margin above the 8 kHz band.")
    cal_ok, why = calib.status(device_name, noise.fs)
    if calib.spl_offset_db is None:
        add("NO_CALIBRATION", "warn", "Uncalibrated: levels are relative (dBFS), absolute SII is not valid.")
    else:
        for r in why:
            add("CAL_STALE", "warn", r)
        if not calib.fr_freqs:
            add("NO_FR_CORRECTION", "info", "No frequency-response calibration file applied.")
    for c in mic["caveats"]:
        add("MIC_" + mic["class"], "warn", c)
    if not T.VERIFIED:
        add("TABLES_UNVERIFIED", "info", "S3.5 tables not yet verified against the purchased standard (see sii_tables.py).")
    sev = {f.severity for f in flags}
    if "fault" in sev:
        grade = "INVALID"
    elif calib.spl_offset_db is None or mic["class"] in ("BUILTIN", "BLUETOOTH", "UNKNOWN"):
        grade = "SCREENING"
    elif "warn" in sev or mic["class"] != "USB_MEASUREMENT" or not calib.fr_freqs or not T.VERIFIED:
        grade = "INDICATIVE"
    else:
        grade = "REFERENCE"
    return flags, grade

# ---- orientation / positioning -------------------------------------------------
def axis_check(levels_a, levels_b, thresh_db=3.0):
    """Two band-level sets of the same steady source with the mic rotated (e.g. 0 deg vs 90 deg)."""
    d = np.asarray(levels_a) - np.asarray(levels_b)
    hf = float(np.mean(d[12:]))   # 2.5-8 kHz
    lf = float(np.mean(d[:8]))
    ok = abs(hf) < thresh_db
    return {"hf_diff_db": hf, "lf_diff_db": lf, "ok": ok,
            "advice": "Orientation insensitive (<%.0f dB HF change)." % thresh_db if ok else
            "HF changes %.1f dB with rotation: off-axis colouration. Point the mic's reference axis at the source "
            "(or follow the mic's free-field/random-incidence guidance) and keep it fixed." % hf}

def distance_check(levels_near, levels_far, d_near=1.0, d_far=2.0):
    """Same source at two distances: estimates direct/reverberant split and proximity effect."""
    a, b = np.asarray(levels_near), np.asarray(levels_far)
    sel = slice(5, 14)  # 500 Hz - 3.15 kHz
    p1 = np.mean(10 ** (a[sel] / 10)); p2 = np.mean(10 ** (b[sel] / 10))
    expected = 20 * np.log10(d_far / d_near)
    measured = 10 * np.log10(p1 / p2)
    k = 1 / d_near**2 - 1 / d_far**2
    A = (p1 - p2) / k
    R = p1 - A / d_near**2
    dc = float(np.sqrt(A / R)) if A > 0 and R > 0 else None
    prox = float((np.mean(a[:4]) - np.mean(a[5:9])) - (np.mean(b[:4]) - np.mean(b[5:9])))
    adv = []
    if measured < expected - 3 and dc is not None:
        adv.append(f"Reverberant field significant (critical distance ~{dc:.2f} m); measure inside it or document the room.")
    elif measured < expected - 3:
        adv.append("Level falls much less than free-field expectation: reverberant/diffuse dominated.")
    else:
        adv.append("Level follows near free-field decay; positioning is not reverberation-limited.")
    if prox > 4:
        adv.append(f"Low frequencies rise {prox:.1f} dB when close: proximity effect - increase working distance.")
    return {"expected_drop_db": float(expected), "measured_drop_db": float(measured), "critical_distance_m": dc,
            "proximity_db": prox, "advice": " ".join(adv)}

# ---- automatic parameters --------------------------------------------------------
def choose_parameters(supported_rates, mic_class, probe, profile):
    """probe: BandAnalysis of ~1.5 s of live input. Returns params + human-readable advice list."""
    rates = supported_rates or [48000]
    fs = next((r for r in (48000, 44100, 96000, 32000, 22050) if r in rates), max(rates))
    p = {"sample_rate": fs, "capture_dtype": "float32 (24-bit-class converter assumed)", "nfft": dsp.choose_nfft(fs),
         "frame_s": 0.125, "window": "hann", "filter_bank": "FFT-integrated 1/3-octave, 160-8000 Hz (18 bands)",
         "clip_threshold_dbfs": -0.1, "min_snr_db": profile.min_snr_db, "wind_lf_margin_db": profile.wind_lf_margin_db}
    adv = []
    if probe is not None:
        if probe.clip_count:
            adv.append(f"Input clips: reduce interface gain by at least {max(6, 6)} dB.")
        elif probe.peak_dbfs > -6:
            adv.append(f"Peak {probe.peak_dbfs:.0f} dBFS: reduce gain ~{probe.peak_dbfs + 12:.0f} dB for speech headroom (target peaks -18..-6 dBFS).")
        elif probe.rms_dbfs < -70:
            adv.append(f"Very low level ({probe.rms_dbfs:.0f} dBFS rms): raise gain ~{-probe.rms_dbfs - 60:.0f} dB or check mic connection. "
                       "Do not change gain after calibration without recalibrating.")
        else:
            adv.append("Gain staging OK (headroom and noise floor adequate).")
    if mic_class in ("BUILTIN", "BLUETOOTH"):
        adv.append("Disable OS 'voice isolation / noise suppression / AGC' in system sound settings if available; residual DSP cannot be excluded.")
    return p, adv
