"""ANSI S3.5-1997 third-octave tables (18 bands, 160-8000 Hz).

IMPORTANT: values were transcribed without access to the purchased standard.
`VERIFIED` stays False until you check them against ANSI/ASA S3.5-1997 (R2007)
Table 3 and supply a JSON override (env SIIMETER_TABLES) containing
{"verified": true, ...}.  While unverified, results can never be graded REFERENCE.
"""
import hashlib, json, os

FREQS = (160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000)
# Band importance (average speech)
IMPORTANCE = (0.0083, 0.0095, 0.0150, 0.0289, 0.0440, 0.0578, 0.0653, 0.0711, 0.0818,
              0.0844, 0.0882, 0.0898, 0.0868, 0.0844, 0.0771, 0.0527, 0.0364, 0.0185)
# Standard speech spectrum level, normal vocal effort (dB re 20 uPa, per Hz)
SPEECH_NORMAL = (32.41, 34.48, 34.75, 33.98, 34.59, 34.27, 32.06, 28.30, 25.01, 23.00,
                 20.15, 17.32, 13.18, 11.55, 9.33, 5.31, 2.59, 1.13)
# Reference internal noise spectrum level
INTERNAL_NOISE = (0.6, -1.7, -3.9, -6.1, -8.2, -9.7, -10.8, -11.9, -12.5, -13.5,
                  -15.4, -17.7, -21.2, -23.2, -21.7, -20.9, -18.2, -17.0)
# Approximate overall-level offsets of raised / loud / shouted effort vs normal (spectrum shape kept)
EFFORT_OFFSET_DB = {"normal": 0.0, "raised": 5.99, "loud": 12.5, "shout": 19.95}

VERIFIED = False
_src = {"importance": IMPORTANCE, "speech_normal": SPEECH_NORMAL, "internal_noise": INTERNAL_NOISE, "freqs": FREQS}
_path = os.environ.get("SIIMETER_TABLES")
if _path and os.path.exists(_path):
    with open(_path) as fh:
        _j = json.load(fh)
    IMPORTANCE = tuple(_j.get("importance", IMPORTANCE))
    SPEECH_NORMAL = tuple(_j.get("speech_normal", SPEECH_NORMAL))
    INTERNAL_NOISE = tuple(_j.get("internal_noise", INTERNAL_NOISE))
    VERIFIED = bool(_j.get("verified", False))

def fingerprint():
    blob = json.dumps({"f": FREQS, "i": IMPORTANCE, "s": SPEECH_NORMAL, "x": INTERNAL_NOISE}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()
