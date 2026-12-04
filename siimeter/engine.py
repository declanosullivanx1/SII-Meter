"""Headless measurement engine: orchestrates devices, calibration, auto-parameters, SII measurement and logging."""
import threading, time, uuid
from pathlib import Path
import numpy as np
from . import dsp, hardware, calibration as cal, guards, profiles, session as S
from .audio import SimulatedSource, SoundDeviceSource

SIM = {"index": "sim", "name": "Simulated source (demo only)", "hostapi": "synthetic", "channels": 1, "default_samplerate": 48000, "is_default": False}

class Engine:
    STATES = ("idle", "calibrating", "measuring", "warning", "review")

    def __init__(self, data_dir=None, on_state=None, on_log=None):
        self.data_dir = Path(data_dir or Path.home() / "SIIMeter"); self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_dir = self.data_dir / "sessions"; self.sessions_dir.mkdir(exist_ok=True)
        self.profiles = profiles.load_profiles(self.data_dir / "config.json")
        self.profile = self.profiles["home"]
        self.host = hardware.host_info()
        self.calib = cal.CalibrationProfile()
        self.mic = hardware.classify_mic("")
        self.device = {}; self.source = None; self.params = {}; self.session = None
        self.state = "idle"; self.lock = threading.RLock()
        self.on_state, self.on_log = on_state or (lambda s: None), on_log or (lambda m: None)
        self.last_result = None; self.location = ""; self.notes = ""

    # ---- helpers
    def set_state(self, s):
        self.state = s; self.on_state(s)
    def log(self, msg):
        self.on_log(msg)
    def list_devices(self):
        return hardware.list_input_devices() + [SIM]
    def set_profile(self, name):
        old = self.profile.name; self.profile = self.profiles[name]
        self._event("parameter_change", {"what": "environment_profile", "from": old, "to": name})
    def _event(self, kind, data):
        if self.session:
            self.session.log(kind, data)

    # ---- device / session
    def open_device(self, dev, fs=None, mic_class_override=None):
        with self.lock:
            self.close_device()
            self.device = dict(dev)
            self.mic = hardware.classify_mic(dev["name"], bool(self.calib.fr_freqs))
            if mic_class_override:
                self.mic = {**hardware.classify_mic(""), "class": mic_class_override, "name": dev["name"],
                            "caveats": [hardware.BUILTIN_CAVEAT] if mic_class_override == "BUILTIN" else []}
            if dev["index"] == "sim":
                self.source = SimulatedSource(); rates = [48000]
                self.mic = {"class": "UNKNOWN", "caveats": [], "name": dev["name"]}
            else:
                rates = hardware.supported_rates(dev["index"])
                self.source = SoundDeviceSource(dev["index"], fs or (rates[0] if rates else 48000))
            self.supported_rates = rates
            self.fs = self.source.fs
            if self.session: self.session.close({"reason": "device_changed"})
            self.session = S.Session(self.sessions_dir, {
                "host": self.host, "device": {**self.device, "supported_rates": rates, "sample_rate": self.fs},
                "mic": self.mic, "environment": self.profile.name, "location": self.location, "profile": profiles.profile_dict(self.profile)})
            self.log(f"Opened {dev['name']} @ {self.fs} Hz ({self.mic['class']})")
            return self.mic

    def close_device(self):
        if self.source:
            self.source.close(); self.source = None

    def close(self):
        self.close_device()
        if self.session and not self.session.closed:
            self.session.close({"reason": "app_exit"})

    # ---- capture / analysis
    def record(self, seconds):
        self.source.flush()
        x = self.source.read(int(seconds * self.fs))
        return x
    def analyze(self, x):
        offset = self.calib.spl_offset_db
        return dsp.analyze_bands(x, self.fs, offset, self.calib.fr_corr_for(dsp.F))

    def auto_configure(self):
        with self.lock:
            probe = self.analyze(self.record(1.5))
            before = dict(self.params)
            self.params, advice = guards.choose_parameters(self.supported_rates, self.mic["class"], probe, self.profile)
            self._event("parameter_change", {"what": "auto_configure", "before": before, "after": self.params, "advice": advice,
                                              "probe": {"peak_dbfs": probe.peak_dbfs, "rms_dbfs": probe.rms_dbfs}})
            return self.params, advice

    def monitor_step(self, seconds=0.25):
        """Lightweight live update for the main screen."""
        if not self.lock.acquire(blocking=False):
            return None
        try:
            n = max(int(self.fs * seconds), dsp.choose_nfft(self.fs))
            x = self.source.read(n)
            a = self.analyze(x)
            live = dsp.compute_sii(dsp.standard_speech_levels(), a.mean_levels)["sii"] if a.calibrated else None
            return {"x": x, "analysis": a, "peak_dbfs": a.peak_dbfs, "rms_dbfs": a.rms_dbfs, "clips": a.clip_count, "live_sii": live}
        finally:
            self.lock.release()

    # ---- calibration
    def calibrate_tone(self, ref_level=94.0, ref_freq=1000.0, seconds=6.0, calibrator="", gain_note=""):
        with self.lock:
            self.set_state("calibrating")
            x = self.record(seconds)
            corr = self.calib.fr_corr_for(np.array([ref_freq]))
            off, checks, problems = cal.calibrate_from_tone(x, self.fs, ref_level, ref_freq, 0.0 if corr is None else float(corr[0]))
            if problems:
                self._event("calibration", {"ok": False, "problems": problems, "checks": checks})
                self.set_state("warning"); return False, problems, checks
            c = self.calib
            c.method, c.spl_offset_db, c.ref_level_db, c.ref_freq_hz = "reference_tone", off, ref_level, ref_freq
            c.calibrator, c.device_name, c.sample_rate, c.gain_note, c.created_utc, c.checks = calibrator, self.device["name"], self.fs, gain_note, time.time(), checks
            self._event("calibration", {"ok": True, "profile": c.to_dict()})
            self.set_state("idle"); return True, [], checks

    def calibrate_sensitivity(self, sens_mv_pa, fullscale_vpeak, gain_note=""):
        c = self.calib
        c.method, c.sensitivity_mv_pa, c.fullscale_vpeak = "sensitivity", sens_mv_pa, fullscale_vpeak
        c.spl_offset_db = cal.offset_from_sensitivity(sens_mv_pa, fullscale_vpeak)
        c.device_name, c.sample_rate, c.gain_note, c.created_utc = self.device.get("name", ""), getattr(self, "fs", 0), gain_note, time.time()
        self._event("calibration", {"ok": True, "profile": c.to_dict()})

    def load_fr(self, path):
        f, d, h, hdr = cal.load_fr_file(path)
        c = self.calib
        c.fr_freqs, c.fr_db, c.fr_file, c.fr_sha256, c.fr_header = f.tolist(), d.tolist(), str(path), h, hdr
        self._event("calibration", {"ok": True, "fr_file": str(path), "fr_sha256": h, "header": hdr})

    # ---- guided orientation
    def orientation_probe(self, seconds=4.0):
        with self.lock:
            return self.analyze(self.record(seconds)).mean_levels

    def wind_check(self, seconds=4.0):
        with self.lock:
            a = self.analyze(self.record(seconds))
        flags, _ = guards.evaluate(a, None, self.calib, self.mic, self.profile, self.device.get("name"), getattr(self.source, "simulated", False))
        return [f for f in flags if f.code in ("WIND_OR_HANDLING", "NOISE_SPIKE", "CLIPPING", "NEAR_CLIP")]

    # ---- the measurement
    def measure(self, noise_s=10.0, speech_s=10.0, mode="measured", effort="normal", progress=None):
        with self.lock:
            self.set_state("measuring")
            note = progress or (lambda m: None)
            ph = getattr(self.source, "set_phase", lambda p: None)
            ph("noise"); note("Recording noise-only...")
            xn = self.record(noise_s); an = self.analyze(xn)
            xs = asp = None; low = np.zeros(18, bool)
            if mode == "measured":
                ph("speech"); note("Recording speech + noise (talker speaks / reference speech plays)...")
                xs = self.record(speech_s); asp = self.analyze(xs)
                speech, low = dsp.speech_from_mixture(asp.mean_levels, an.mean_levels)
            else:
                speech = dsp.standard_speech_levels(effort)
            r = dsp.compute_sii(speech, an.mean_levels)
            flags, grade = guards.evaluate(an, asp, self.calib, self.mic, self.profile, self.device.get("name"),
                                           getattr(self.source, "simulated", False), mode, int(low.sum()))
            tot = lambda lv: 10 * np.log10(np.sum(10 ** (np.asarray(lv) / 10)))
            mid = str(uuid.uuid4())[:8]
            audio = {"noise": self.session.save_audio(f"{mid}_noise", xn, self.fs)}
            if xs is not None:
                audio["speech_plus_noise"] = self.session.save_audio(f"{mid}_speech", xs, self.fs)
            res = {"measurement_id": mid, "environment": self.profile.name, "location": self.location, "notes": self.notes,
                   "sii": r["sii"], "rating": dsp.rating(r["sii"]), "grade": grade, "speech_mode": mode, "effort": effort,
                   "snr_db": float(tot(speech) - tot(an.mean_levels)), "bands": r, "flags": [f.to_dict() for f in flags],
                   "noise_stability": an.stability(), "noise_laeq_db": an.laeq_db, "noise_leq_db": an.leq_db,
                   "speech_laeq_db": asp.laeq_db if asp else None, "peak_dbfs": an.peak_dbfs, "clip_count": an.clip_count,
                   "overload_count": an.clip_count + (asp.clip_count if asp else 0), "mic": self.mic, "calibration": self.calib.to_dict(),
                   "params": self.params, "audio": audio, "tables_verified": S.T.VERIFIED, "low_margin_bands": int(low.sum())}
            self._event("measurement", res)
            self.last_result = res
            self.set_state("warning" if any(f.severity in ("warn", "fault") for f in flags) else "review")
            return res
