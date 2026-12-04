"""Band analysis (FFT-based 1/3-octave) and SII computation."""
from dataclasses import dataclass
import numpy as np
from . import sii_tables as T

F = np.array(T.FREQS, float)
BW = F * (2 ** (1 / 6) - 2 ** (-1 / 6))
LO, HI = F * 2 ** (-1 / 6), F * 2 ** (1 / 6)

def choose_nfft(fs):
    """Smallest power of two giving >= 6 bins inside the 160 Hz band."""
    n = 1024
    while fs / n > BW[0] / 6:
        n *= 2
    return n

def a_weight_db(f):
    f = np.maximum(np.asarray(f, float), 1e-3)
    ra = 12194**2 * f**4 / ((f**2 + 20.6**2) * np.sqrt((f**2 + 107.7**2) * (f**2 + 737.9**2)) * (f**2 + 12194**2))
    return 20 * np.log10(ra) + 2.0

def _db(p):
    return 10 * np.log10(np.maximum(p, 1e-300))

def _frame_power(x, fs, nfft, hop):
    w = np.hanning(nfft)
    scale = 2.0 / (nfft * np.sum(w**2))
    nfr = 1 + (len(x) - nfft) // hop
    idx = np.arange(nfft)[None, :] + hop * np.arange(nfr)[:, None]
    P = np.abs(np.fft.rfft(x[idx] * w, axis=1)) ** 2 * scale
    P[:, 0] /= 2
    P[:, -1] /= 2
    return P, np.fft.rfftfreq(nfft, 1 / fs)

@dataclass
class BandAnalysis:
    fs: int
    duration_s: float
    spl_offset_db: float
    frame_levels: np.ndarray      # frames x 18 (dB SPL, or dBFS if offset 0)
    mean_levels: np.ndarray       # energy-mean band levels
    frame_broadband_db: np.ndarray
    frame_lf_db: np.ndarray       # 20-100 Hz
    leq_db: float
    laeq_db: float
    peak_dbfs: float
    rms_dbfs: float
    clip_count: int
    calibrated: bool

    def stability(self):
        b = self.frame_broadband_db
        med = float(np.median(b))
        return {"std_db": float(np.std(b)), "p95_minus_median_db": float(np.percentile(b, 95) - med),
                "spike_frames": int(np.sum(b > med + 10)), "frames": int(len(b))}

def analyze_bands(x, fs, spl_offset_db=None, fr_corr_db=None, frame_s=0.125):
    """x: float samples in [-1,1]. spl_offset_db: SPL = dBFS(rms) + offset (None => uncalibrated, dBFS)."""
    x = np.asarray(x, float)
    nfft = choose_nfft(fs)
    if len(x) < nfft:
        raise ValueError("signal too short for analysis")
    hop = max(1, int(frame_s * fs))
    P, f = _frame_power(x, fs, nfft, hop)
    off = 0.0 if spl_offset_db is None else float(spl_offset_db)
    corr = np.zeros(len(F)) if fr_corr_db is None else np.asarray(fr_corr_db, float)
    fl = np.empty((P.shape[0], len(F)))
    for i in range(len(F)):
        m = (f >= LO[i]) & (f < HI[i])
        fl[:, i] = _db(P[:, m].sum(axis=1)) + off - corr[i]
    mean = _db(np.mean(10 ** (fl / 10), axis=0))
    lf = (f >= 20) & (f <= 100)
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    rms = float(np.sqrt(np.mean(x**2)))
    aw = 10 ** (a_weight_db(f) / 10)
    return BandAnalysis(
        fs=fs, duration_s=len(x) / fs, spl_offset_db=off, frame_levels=fl, mean_levels=mean,
        frame_broadband_db=_db(P.sum(axis=1)) + off, frame_lf_db=_db(P[:, lf].sum(axis=1)) + off,
        leq_db=float(_db(np.mean(P.sum(axis=1))) + off), laeq_db=float(_db(np.mean((P * aw).sum(axis=1))) + off),
        peak_dbfs=float(20 * np.log10(max(peak, 1e-12))), rms_dbfs=float(20 * np.log10(max(rms, 1e-12))),
        clip_count=int(np.sum(np.abs(x) >= 0.999)), calibrated=spl_offset_db is not None)

def speech_from_mixture(mix_levels, noise_levels, min_margin_db=3.0):
    """Power-subtract noise from a speech+noise band measurement. Returns (levels, low_margin_band_mask)."""
    mix, noi = np.asarray(mix_levels, float), np.asarray(noise_levels, float)
    d = 10 ** (mix / 10) - 10 ** (noi / 10)
    low = (mix - noi) < min_margin_db
    out = np.where(d > 0, _db(np.maximum(d, 1e-300)), noi - 20.0)
    return out, low

def standard_speech_levels(effort="normal", extra_offset_db=0.0):
    """Band levels (not spectrum levels) of the standard speech spectrum."""
    return np.array(T.SPEECH_NORMAL) + BW_DB() + T.EFFORT_OFFSET_DB[effort] + extra_offset_db

def BW_DB():
    return 10 * np.log10(BW)

def compute_sii(speech_band_db, noise_band_db, hearing_threshold_db=None):
    """ANSI S3.5-1997 third-octave procedure. Inputs: band levels (dB) at the listener position."""
    E = np.asarray(speech_band_db, float) - BW_DB()
    N = np.asarray(noise_band_db, float) - BW_DB()
    X = np.array(T.INTERNAL_NOISE) + (0.0 if hearing_threshold_db is None else np.asarray(hearing_threshold_db, float))
    U = np.array(T.SPEECH_NORMAL)
    n = len(F)
    V = E - 24.0                                   # self-speech masking
    B = np.maximum(N, V)
    C = -80.0 + 0.6 * (B + 10 * np.log10(F) - 6.353)   # spread-of-masking slope
    Z = np.empty(n)
    for i in range(n):
        s = 10 ** (0.1 * N[i])
        for k in range(i):
            s += 10 ** (0.1 * (B[k] + 3.32 * C[k] * np.log10(0.89 * F[i] / F[k])))
        Z[i] = 10 * np.log10(s)
    D = np.maximum(Z, X)
    K = np.clip((E - D + 15.0) / 30.0, 0.0, 1.0)  # band audibility
    L = np.clip(1.0 - (E - U - 10.0) / 160.0, 0.0, 1.0)  # level distortion
    I = np.array(T.IMPORTANCE)
    contrib = I * L * K
    return {"sii": float(np.sum(contrib)), "freqs": list(map(int, F)), "importance": I.tolist(),
            "speech_spectrum_db": E.tolist(), "noise_spectrum_db": N.tolist(), "masking_Z_db": Z.tolist(),
            "internal_noise_db": X.tolist(), "disturbance_D_db": D.tolist(), "audibility_K": K.tolist(),
            "level_distortion_L": L.tolist(), "contribution": contrib.tolist(),
            "band_snr_db": (E - N).tolist(), "speech_band_db": list(map(float, speech_band_db)),
            "noise_band_db": list(map(float, noise_band_db))}

def rating(sii):
    return ("bad" if sii < 0.30 else "poor" if sii < 0.45 else "fair" if sii < 0.60 else "good" if sii < 0.75 else "excellent")
