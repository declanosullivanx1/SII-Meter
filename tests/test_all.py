import json, os, tempfile, unittest
from pathlib import Path
import numpy as np
from siimeter import dsp, calibration as cal, guards, hardware, profiles, session as S, ui_blueprint as bp, sii_tables as T
from siimeter.audio import SimulatedSource
from siimeter.engine import Engine, SIM

SPEECH = dsp.standard_speech_levels()

class TestSII(unittest.TestCase):
    def test_importance_sums_to_one(self):
        self.assertAlmostEqual(sum(T.IMPORTANCE), 1.0, places=3)
    def test_quiet_gives_near_one(self):
        self.assertGreater(dsp.compute_sii(SPEECH, np.full(18, -60.0))["sii"], 0.97)
    def test_overwhelming_noise_gives_zero(self):
        self.assertAlmostEqual(dsp.compute_sii(SPEECH, SPEECH + 20)["sii"], 0.0, places=3)
    def test_monotonic_in_noise(self):
        v = [dsp.compute_sii(SPEECH, SPEECH + d)["sii"] for d in (-20, -10, 0, 10, 15)]
        self.assertTrue(all(a > b for a, b in zip(v, v[1:])))
    def test_band_snr_audibility_range(self):
        r = dsp.compute_sii(SPEECH, SPEECH)
        self.assertTrue(all(0 <= k <= 1 for k in r["audibility_K"]))
    def test_band_levels_known_tone(self):
        fs = 48000; t = np.arange(fs * 2) / fs
        x = np.sqrt(2) * 0.1 * np.sin(2 * np.pi * 1000 * t)          # rms 0.1 -> -20 dBFS
        a = dsp.analyze_bands(x, fs, spl_offset_db=114.0)
        i = dsp.T.FREQS.index(1000)
        self.assertAlmostEqual(a.mean_levels[i], 94.0, delta=0.3)
        self.assertLess(a.mean_levels[i - 3], 60)
    def test_speech_from_mixture(self):
        n = np.full(18, 40.0); mix = 10 * np.log10(10 ** 6.0 + 10 ** 4.0)
        s, low = dsp.speech_from_mixture(np.full(18, mix), n)
        np.testing.assert_allclose(s, 60.0, atol=1e-6); self.assertFalse(low.any())

class TestCalibration(unittest.TestCase):
    def test_sensitivity_offset(self):
        # 1 Pa -> 94 dB; 50 mV/Pa, 1 V peak FS: full-scale-peak 1 V = 20 Pa
        off = cal.offset_from_sensitivity(50.0, 1.0)
        self.assertAlmostEqual(off, 20 * np.log10(20 / 2e-5), places=6)
    def test_tone_calibration_recovers_offset(self):
        s = SimulatedSource(); s.set_scene(tone_spl=94, noise_spl=30)
        off, chk, pr = cal.calibrate_from_tone(s.read(48000 * 5), 48000)
        self.assertEqual(pr, []); self.assertAlmostEqual(off, SimulatedSource.SIM_OFFSET, delta=0.05)
    def test_wrong_tone_rejected(self):
        s = SimulatedSource(); s.set_scene(tone_spl=94, tone_hz=2000, noise_spl=30)
        off, chk, pr = cal.calibrate_from_tone(s.read(48000 * 5), 48000)
        self.assertIsNone(off); self.assertTrue(pr)
    def test_clipped_tone_rejected(self):
        s = SimulatedSource(); s.set_scene(tone_spl=94, noise_spl=30, gain_db=30)
        off, chk, pr = cal.calibrate_from_tone(s.read(48000 * 5), 48000); self.assertIsNone(off)
    def test_fr_file_and_expiry(self):
        d = tempfile.mkdtemp(); p = Path(d, "mic.txt")
        p.write_text('"Sens Factor =-1.378dB, SERNO: 7000001"\n20 1.0\n1000 0.0\n20000 -2.0\n')
        f, db, h, hdr = cal.load_fr_file(p); self.assertEqual(hdr["sens_factor_db"], -1.378)
        c = cal.CalibrationProfile(method="reference_tone", spl_offset_db=110, created_utc=1.0, fr_freqs=f.tolist(), fr_db=db.tolist())
        self.assertEqual(len(c.fr_corr_for(dsp.F)), 18)
        ok, why = c.status(now=3600 * 48); self.assertFalse(ok)
        self.assertFalse(cal.CalibrationProfile().status()[0])

class TestGuards(unittest.TestCase):
    def _an(self, x, off=110.0):
        return dsp.analyze_bands(x, 48000, off)
    def test_clipping_is_fault(self):
        x = np.clip(np.random.default_rng(0).standard_normal(48000 * 2) * 2, -1, 1)
        c = cal.CalibrationProfile(method="reference_tone", spl_offset_db=110, created_utc=__import__("time").time())
        fl, g = guards.evaluate(self._an(x), None, c, hardware.classify_mic("UMIK-1", True), profiles.PRESETS["home"], "")
        self.assertIn("CLIPPING", [f.code for f in fl]); self.assertEqual(g, "INVALID")
    def test_uncalibrated_builtin_is_screening(self):
        x = 0.01 * np.random.default_rng(0).standard_normal(48000 * 2)
        fl, g = guards.evaluate(dsp.analyze_bands(x, 48000), None, cal.CalibrationProfile(), hardware.classify_mic("MacBook Pro Microphone"), profiles.PRESETS["office"], "")
        codes = [f.code for f in fl]; self.assertIn("NO_CALIBRATION", codes); self.assertIn("MIC_BUILTIN", codes); self.assertEqual(g, "SCREENING")
    def test_reference_requires_verified_tables(self):
        x = 0.01 * np.random.default_rng(0).standard_normal(48000 * 2)
        c = cal.CalibrationProfile(method="reference_tone", spl_offset_db=110, created_utc=__import__("time").time(), fr_freqs=[20, 20000], fr_db=[0, 0])
        _, g = guards.evaluate(self._an(x), None, c, hardware.classify_mic("UMIK-1", True), profiles.PRESETS["office"], "")
        self.assertEqual(g, "REFERENCE" if T.VERIFIED else "INDICATIVE")
    def test_wind_detected(self):
        s = SimulatedSource(); s.set_scene(wind=True, noise_spl=45)
        fl, _ = guards.evaluate(self._an(s.read(48000 * 4)), None, cal.CalibrationProfile(), hardware.classify_mic("UMIK-1"), profiles.PRESETS["outdoors"], "")
        self.assertIn("WIND_OR_HANDLING", [f.code for f in fl])
    def test_distance_check_free_field_and_reverb(self):
        near = np.full(18, 70.0); far = near - 6.02
        r = guards.distance_check(near, far); self.assertIn("free-field", r["advice"])
        r2 = guards.distance_check(near, near - 1.0); self.assertIn("everberant", r2["advice"])
    def test_axis_check(self):
        a = np.full(18, 60.0); b = a.copy(); b[12:] -= 6
        self.assertFalse(guards.axis_check(a, b)["ok"]); self.assertTrue(guards.axis_check(a, a)["ok"])
    def test_auto_params(self):
        s = SimulatedSource(); s.set_scene(gain_db=40)
        p, adv = guards.choose_parameters([44100, 48000], "BUILTIN", dsp.analyze_bands(s.read(48000 * 2), 48000), profiles.PRESETS["home"])
        self.assertEqual(p["sample_rate"], 48000); self.assertTrue(any("gain" in a.lower() for a in adv))

class TestSession(unittest.TestCase):
    def _run(self):
        d = tempfile.mkdtemp(); e = Engine(d); e.open_device(SIM)
        e.source.set_scene(tone_spl=94, noise_spl=30); self.assertTrue(e.calibrate_tone()[0])
        e.source.set_scene(tone_spl=None, noise_spl=45, speech_spl=62)
        r = e.measure(3, 3, "measured"); e.close(); return d, e, r
    def test_engine_end_to_end(self):
        d, e, r = self._run()
        self.assertGreater(r["sii"], 0.8); self.assertAlmostEqual(r["snr_db"], 17.7, delta=1.5)
        self.assertIn("SIMULATED", [f["code"] for f in r["flags"]]); self.assertEqual(r["grade"], "INVALID")
        self.assertTrue(S.verify(e.session.dir)[0])
    def test_tamper_detection(self):
        d, e, r = self._run(); p = Path(e.session.dir, "events.jsonl"); os.chmod(p, 0o644)
        p.write_text(p.read_text().replace('"environment":"home"', '"environment":"xxxx"', 1)); self.assertFalse(S.verify(e.session.dir)[0])
    def test_audio_tamper_detection(self):
        d, e, r = self._run(); w = next(Path(e.session.dir).glob("*_noise.wav")); os.chmod(w, 0o644)
        b = bytearray(w.read_bytes()); b[-5] ^= 0xFF; w.write_bytes(bytes(b)); ok, pr = S.verify(e.session.dir)
        self.assertFalse(ok); self.assertTrue(any("audio hash" in x for x in pr))
    def test_exports_and_search(self):
        d, e, r = self._run(); out = tempfile.mkdtemp()
        S.export_json(e.session.dir, f"{out}/a.json"); S.export_csv(e.session.dir, f"{out}/a.csv"); S.export_report(e.session.dir, f"{out}/a.md")
        j = json.load(open(f"{out}/a.json")); self.assertTrue(j["integrity_ok"]); self.assertEqual(j["software"]["algorithm"].split("/")[0], "SII-S3.5-1997-third-octave")
        self.assertEqual(len(open(f"{out}/a.csv").read().splitlines()), 19)
        self.assertIn("SII =", open(f"{out}/a.md").read())
        self.assertEqual(len(S.list_sessions(Path(d) / "sessions", environment="home")), 1)
        self.assertEqual(S.list_sessions(Path(d) / "sessions", environment="office"), [])

class TestBlueprintAndProfiles(unittest.TestCase):
    def test_blueprint_valid(self):
        self.assertEqual(bp.validate(), [])
    def test_states(self):
        self.assertEqual(set(bp.STATES), {"idle", "calibrating", "measuring", "warning", "review"})
    def test_presets_and_user_profile(self):
        d = tempfile.mkdtemp(); p = Path(d, "c.json"); p.write_text(json.dumps({"user_profiles": [{"name": "classroom", "min_snr_db": 5.0}]}))
        pr = profiles.load_profiles(p); self.assertTrue({"home", "outdoors", "office", "classroom"} <= set(pr)); self.assertFalse(pr["classroom"].builtin)
    def test_mic_classes(self):
        for n, c in (("MacBook Pro Microphone", "BUILTIN"), ("Blue Yeti", "USB_CONDENSER"), ("UMIK-1", "USB_MEASUREMENT")):
            self.assertEqual(hardware.classify_mic(n)["class"], c)
        self.assertIn("automatic gain", hardware.classify_mic("Built-in Microphone")["caveats"][0])

if __name__ == "__main__":
    unittest.main()
