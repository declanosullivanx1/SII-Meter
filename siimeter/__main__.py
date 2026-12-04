import argparse, json, sys

def demo(data_dir):
    from .engine import Engine, SIM
    from . import session as S
    e = Engine(data_dir); e.open_device(SIM)
    e.source.set_scene(tone_spl=94, noise_spl=30); print("calibration:", e.calibrate_tone()[0])
    e.source.set_scene(tone_spl=None, noise_spl=45, speech_spl=62)
    e.auto_configure(); r = e.measure(4, 4, "measured")
    print(json.dumps({k: r[k] for k in ("sii", "rating", "grade", "snr_db")}, indent=1), [f["code"] for f in r["flags"]])
    e.close(); print("integrity:", S.verify(e.session.dir)); print("session:", e.session.dir)

def main():
    ap = argparse.ArgumentParser(prog="siimeter")
    ap.add_argument("--demo", action="store_true", help="headless simulated measurement (no GUI/hardware)")
    ap.add_argument("--data-dir", default=None)
    a = ap.parse_args()
    if a.demo:
        demo(a.data_dir); return
    from .gui import run
    run(a.data_dir)

if __name__ == "__main__":
    main()
