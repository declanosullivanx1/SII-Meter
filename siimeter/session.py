"""Forensic session logging: hash-chained append-only event logs, read-only audio snapshots, exports."""
import csv, hashlib, json, os, platform, stat, time, uuid, wave
from pathlib import Path
import numpy as np
from . import __version__, ALGORITHM_VERSION, sii_tables as T

def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o

def canon(o):
    return json.dumps(_clean(o), sort_keys=True, separators=(",", ":"), ensure_ascii=True)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def software_versions():
    return {"app": __version__, "algorithm": ALGORITHM_VERSION, "numpy": np.__version__, "python": platform.python_version(),
            "sii_tables_sha256": T.fingerprint(), "sii_tables_verified": T.VERIFIED}

def _readonly(p):
    os.chmod(p, stat.S_IREAD)

class Session:
    def __init__(self, root, meta):
        ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        self.id = f"{ts}_{uuid.uuid4().hex[:8]}"
        self.dir = Path(root) / self.id
        self.dir.mkdir(parents=True, exist_ok=False)
        self.path = self.dir / "events.jsonl"
        self.seq, self.prev, self.closed = 0, "0" * 64, False
        self.log("session_opened", {"session_id": self.id, "software": software_versions(), **meta})

    def log(self, kind, data):
        if self.closed:
            raise RuntimeError("session closed")
        rec = {"seq": self.seq, "ts_utc": time.time(), "kind": kind, "data": _clean(data), "prev": self.prev}
        rec["hash"] = sha(canon(rec).encode())
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(canon(rec) + "\n"); fh.flush(); os.fsync(fh.fileno())
        self.seq += 1; self.prev = rec["hash"]
        return rec

    def save_audio(self, name, x, fs):
        """32-bit PCM WAV of the exact analysed samples; written read-only, hash returned for the event log."""
        p = self.dir / f"{name}.wav"
        if p.exists():
            raise FileExistsError(p)
        pcm = (np.clip(np.asarray(x, float), -1, 1) * 2147483647).astype("<i4")
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1); w.setsampwidth(4); w.setframerate(int(fs)); w.writeframes(pcm.tobytes())
        _readonly(p)
        return {"file": p.name, "sha256": sha(p.read_bytes()), "samples": int(len(x)), "fs": int(fs)}

    def close(self, summary=None):
        self.log("session_closed", summary or {})
        self.closed = True
        _readonly(self.path)

def read_events(session_dir):
    with open(Path(session_dir) / "events.jsonl", encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]

def verify(session_dir):
    """Recompute the hash chain and every referenced audio hash. Returns (ok, problems)."""
    problems, prev = [], "0" * 64
    try:
        events = read_events(session_dir)
    except Exception as e:
        return False, [f"unreadable log: {e}"]
    for i, e in enumerate(events):
        body = {k: v for k, v in e.items() if k != "hash"}
        if e.get("seq") != i:
            problems.append(f"event {i}: sequence gap")
        if e.get("prev") != prev:
            problems.append(f"event {i}: broken chain link")
        if sha(canon(body).encode()) != e.get("hash"):
            problems.append(f"event {i}: content hash mismatch")
        prev = e.get("hash")
        for ref in (e["data"].get("audio") or {}).values():
            fp = Path(session_dir) / ref["file"]
            if not fp.exists():
                problems.append(f"event {i}: missing {ref['file']}")
            elif sha(fp.read_bytes()) != ref["sha256"]:
                problems.append(f"event {i}: audio hash mismatch {ref['file']}")
    if events and events[-1]["kind"] != "session_closed":
        problems.append("session not closed (possible crash/interruption); chain still verified up to last event")
    return (not [p for p in problems if "not closed" not in p]), problems

def summarize(session_dir):
    ev = read_events(session_dir)
    opened = ev[0]["data"]
    ms = [e for e in ev if e["kind"] == "measurement"]
    last = ms[-1]["data"] if ms else {}
    return {"id": opened.get("session_id", Path(session_dir).name), "dir": str(session_dir), "started": ev[0]["ts_utc"],
            "environment": last.get("environment") or opened.get("environment"), "location": last.get("location", opened.get("location", "")),
            "device": opened.get("device", {}).get("name", ""), "mic_class": opened.get("mic", {}).get("class", ""),
            "n_measurements": len(ms), "sii": last.get("sii"), "grade": last.get("grade"), "closed": ev[-1]["kind"] == "session_closed",
            "notes": " ".join(m["data"].get("notes", "") for m in ms)}

def list_sessions(root, text="", environment="", grade="", since=None, until=None):
    out = []
    for d in sorted(Path(root).glob("*/events.jsonl")):
        try:
            s = summarize(d.parent)
        except Exception:
            continue
        hay = json.dumps(s).lower()
        if text and text.lower() not in hay: continue
        if environment and s["environment"] != environment: continue
        if grade and s["grade"] != grade: continue
        if since and s["started"] < since: continue
        if until and s["started"] > until: continue
        out.append(s)
    return out[::-1]

# ---- exports ------------------------------------------------------------------------
def export_json(session_dir, dest):
    ev = read_events(session_dir)
    ok, probs = verify(session_dir)
    doc = {"export_format": "siimeter-session/1", "integrity_ok": ok, "integrity_problems": probs,
           "software": software_versions(), "events": ev}
    Path(dest).write_text(json.dumps(_clean(doc), indent=2), encoding="utf-8")
    return dest

def export_csv(session_dir, dest):
    ms = [e for e in read_events(session_dir) if e["kind"] == "measurement"]
    cols = ["measurement_id", "timestamp_utc", "environment", "location", "mic_class", "calibration_method", "grade", "sii",
            "band_hz", "importance", "speech_db", "noise_db", "band_snr_db", "masking_Z_db", "audibility_K", "contribution", "flags"]
    with open(dest, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(cols)
        for e in ms:
            d, b = e["data"], e["data"]["bands"]
            for i, f in enumerate(b["freqs"]):
                w.writerow([d["measurement_id"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(e["ts_utc"])), d["environment"], d["location"],
                            d["mic"]["class"], d["calibration"]["method"], d["grade"], round(d["sii"], 4), f, b["importance"][i],
                            round(b["speech_band_db"][i], 2), round(b["noise_band_db"][i], 2), round(b["band_snr_db"][i], 2),
                            round(b["masking_Z_db"][i], 2), round(b["audibility_K"][i], 3), round(b["contribution"][i], 5),
                            ";".join(x["code"] for x in d["flags"])])
    return dest

def export_report(session_dir, dest):
    ev = read_events(session_dir); op = ev[0]["data"]; ok, probs = verify(session_dir)
    L = [f"# SII Measurement Report - {op['session_id']}", "",
         f"Integrity: {'VERIFIED' if ok else 'FAILED'} {'; '.join(probs)}", "",
         "## Provenance", f"- Software: {json.dumps(op['software'])}", f"- Host: {json.dumps(op['host'])}",
         f"- Device: {json.dumps(op['device'])}", f"- Microphone: {json.dumps(op['mic'])}", ""]
    for e in ev:
        if e["kind"] == "measurement":
            d = e["data"]
            L += [f"## Measurement {d['measurement_id']} ({time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime(e['ts_utc']))})",
                  f"- Environment: {d['environment']} | Location: {d['location']} | Notes: {d['notes']}",
                  f"- **SII = {d['sii']:.3f}** ({d['rating']}), validity grade **{d['grade']}**, speech mode: {d['speech_mode']}",
                  f"- Overall SNR {d['snr_db']:.1f} dB, noise LAeq {d['noise_laeq_db']:.1f}, speech+noise LAeq {d['speech_laeq_db']}",
                  f"- Calibration: {d['calibration']['method']} offset={d['calibration']['spl_offset_db']} created={d['calibration']['created_utc']}",
                  "- Flags: " + ("; ".join(f"[{f['severity']}] {f['code']}: {f['message']}" for f in d["flags"]) or "none"),
                  "", "| Hz | I | speech dB | noise dB | SNR | K | contrib |", "|---|---|---|---|---|---|---|"]
            b = d["bands"]
            L += [f"| {f} | {b['importance'][i]:.4f} | {b['speech_band_db'][i]:.1f} | {b['noise_band_db'][i]:.1f} | {b['band_snr_db'][i]:.1f} | {b['audibility_K'][i]:.2f} | {b['contribution'][i]:.4f} |"
                  for i, f in enumerate(b["freqs"])] + [""]
        elif e["kind"] in ("parameter_change", "calibration"):
            L.append(f"- [{e['kind']}] {json.dumps(e['data'])[:400]}")
    Path(dest).write_text("\n".join(L), encoding="utf-8")
    return dest
