"""Audio sources: real devices through sounddevice, and a physics-free simulator for demos/tests."""
import queue, threading
import numpy as np
from . import sii_tables as T, dsp

class SoundDeviceSource:
    simulated = False
    def __init__(self, device, fs, channels=1):
        import sounddevice as sd
        self.sd, self.fs, self.q = sd, fs, queue.Queue()
        self.stream = sd.InputStream(device=device, samplerate=fs, channels=channels, dtype="float32",
                                     callback=self._cb, blocksize=0)
        self.stream.start()
    def _cb(self, indata, frames, time_info, status):
        self.q.put((indata[:, 0].copy(), bool(status)))
    def flush(self):
        while not self.q.empty():
            self.q.get_nowait()
    def read(self, n):
        out, got, over = [], 0, False
        while got < n:
            blk, st = self.q.get(timeout=5)
            out.append(blk); got += len(blk); over |= st
        self.overflow = over
        return np.concatenate(out)[:n].astype(float)
    def close(self):
        self.stream.stop(); self.stream.close()

class SimulatedSource:
    """Synthetic scenes at known SPL. SPL = dBFS + SIM_OFFSET. NOT a measurement: results are always flagged SIMULATED."""
    simulated = True
    SIM_OFFSET = 110.0
    def __init__(self, fs=48000, seed=1):
        self.fs, self.rng = fs, np.random.default_rng(seed)
        self.scene = {"noise_spl": 45.0, "speech_spl": None, "tone_spl": None, "tone_hz": 1000.0, "gain_db": 0.0, "wind": False}
    def set_scene(self, **kw):
        self.scene.update(kw)
    def flush(self):
        pass
    def set_phase(self, phase):
        """'noise' mutes the speech component; 'speech' enables it (scene speech_spl)."""
        self.phase = phase
    def _shaped(self, n, level_fn, spl):
        w = self.rng.standard_normal(n)
        X = np.fft.rfft(w)
        f = np.fft.rfftfreq(n, 1 / self.fs)
        X *= 10 ** (level_fn(np.maximum(f, 20)) / 20)
        y = np.fft.irfft(X, n)
        return y * (10 ** ((spl - self.SIM_OFFSET) / 20) / np.sqrt(np.mean(y**2)))
    def read(self, n):
        s, g = self.scene, 10 ** (self.scene["gain_db"] / 20)
        pink = lambda f: -3 * np.log2(f / 1000.0) - 10 * (f < 100)   # room-noise-like tilt
        x = self._shaped(n, pink, s["noise_spl"])
        if s["speech_spl"] is not None and getattr(self, "phase", "speech") == "speech":
            lv = np.array(T.SPEECH_NORMAL) + dsp.BW_DB()
            sp = lambda f: np.interp(np.log10(f), np.log10(T.FREQS), lv)
            x = x + self._shaped(n, sp, s["speech_spl"])
        if s["tone_spl"] is not None:
            t = np.arange(n) / self.fs
            x = x + np.sqrt(2) * 10 ** ((s["tone_spl"] - self.SIM_OFFSET) / 20) * np.sin(2 * np.pi * s["tone_hz"] * t)
        if s["wind"]:
            x = x + self._shaped(n, lambda f: -30 * np.log10(np.maximum(f, 20) / 20) * (f > 20), s["noise_spl"] + 25) * (self.rng.random() > 0.3)
        self.overflow = False
        return np.clip(x * g, -1.0, 1.0)
    def close(self):
        pass
