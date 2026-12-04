"""Tkinter + Matplotlib GUI built from ui_blueprint specifications."""
import json, queue, threading, time, tkinter as tk
from tkinter import filedialog, messagebox, ttk
import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from . import dsp, hardware, guards, session as S, ui_blueprint as bp
from .engine import Engine

def build_regions(parent, screen):
    """Create the grid + one LabelFrame per blueprint region (proportions come from the blueprint)."""
    for i, w in enumerate(screen.row_weights): parent.rowconfigure(i, weight=w)
    for i, w in enumerate(screen.col_weights): parent.columnconfigure(i, weight=w, minsize=0)
    out = {}
    for r in screen.regions:
        f = ttk.LabelFrame(parent, text=r.id.replace("_", " ").title())
        f.grid(row=r.row, column=r.col, rowspan=r.rowspan, columnspan=r.colspan, sticky="nsew", padx=3, pady=3)
        out[r.id] = f
    return out

class App:
    def __init__(self, data_dir=None):
        self.root = tk.Tk(); self.root.title("SII Meter")
        self.root.minsize(*bp.SCREENS["measure"].min_size)
        self.eng = Engine(data_dir, on_state=lambda s: self.ui_q.put(("state", s)), on_log=lambda m: self.ui_q.put(("log", m)))
        self.ui_q = queue.Queue(); self.monitoring = False; self.busy = False
        self.devices = self.eng.list_devices()
        self.banner = tk.Label(self.root, text="", fg="white", anchor="w", padx=8); self.banner.pack(side="bottom", fill="x")
        self.nb = ttk.Notebook(self.root); self.nb.pack(fill="both", expand=True)
        self.screens = {}
        for sid, sc in bp.SCREENS.items():
            fr = ttk.Frame(self.nb); self.nb.add(fr, text=f"{sc.title}  [{sc.hotkey}]")
            self.screens[sid] = build_regions(fr, sc)
        for i, sid in enumerate(bp.SCREENS):
            self.root.bind(f"<Control-Key-{i+1}>", lambda e, i=i: self.nb.select(i))
        self.build_measure(); self.build_hardware(); self.build_bands(); self.build_history()
        self.apply_state("idle"); self.root.after(100, self.poll)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- state / threading
    def apply_state(self, s):
        st = bp.STATES[s]; self.banner.config(text="  " + st["banner"], bg=st["color"])
        for name, w in self.gated.items():
            w.config(state="normal" if name in st["enabled"] else "disabled")
    def task(self, fn, done=None):
        if self.busy: return
        self.busy = True
        def run():
            try: res = fn(); err = None
            except Exception as e: res, err = None, e
            self.ui_q.put(("done", (done, res, err)))
        threading.Thread(target=run, daemon=True).start()
    def poll(self):
        try:
            while True:
                k, v = self.ui_q.get_nowait()
                if k == "state": self.apply_state(v)
                elif k == "log": self.status_add(v)
                elif k == "mon": self.on_monitor(v)
                elif k == "prog": self.progress.config(text=v)
                elif k == "done":
                    self.busy = False; done, res, err = v
                    if err: messagebox.showerror("Error", str(err)); self.eng.set_state("warning")
                    elif done: done(res)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)
    def status_add(self, m):
        self.status.config(state="normal"); self.status.insert("end", m + "\n"); self.status.see("end"); self.status.config(state="disabled")

    # ---------- screen 1: measurement
    def build_measure(self):
        R, e = self.screens["measure"], self.eng
        pb = R["profile_bar"]; self.gated = {}
        self.profile_var = tk.StringVar(value="home")
        ttk.Label(pb, text="Environment").pack(side="left", padx=4)
        c = ttk.Combobox(pb, textvariable=self.profile_var, values=list(e.profiles), width=12, state="readonly"); c.pack(side="left")
        c.bind("<<ComboboxSelected>>", lambda _: self.set_profile())
        ttk.Label(pb, text="Device").pack(side="left", padx=4)
        self.dev_var = tk.StringVar(); self.dev_cb = ttk.Combobox(pb, textvariable=self.dev_var, width=34, state="readonly",
                                      values=[d["name"] for d in self.devices]); self.dev_cb.pack(side="left")
        self.dev_cb.bind("<<ComboboxSelected>>", lambda _: self.open_device())
        self.loc = tk.StringVar(); self.note = tk.StringVar()
        for lab, v, w in (("Location", self.loc, 16), ("Notes", self.note, 28)):
            ttk.Label(pb, text=lab).pack(side="left", padx=4); ttk.Entry(pb, textvariable=v, width=w).pack(side="left")
        self.gated["start"] = b = ttk.Button(pb, text="Start monitor", command=self.toggle_monitor); b.pack(side="right", padx=4)
        self.status = tk.Text(R["setup_status"], height=12, width=34, wrap="word", state="disabled"); self.status.pack(fill="both", expand=True)
        self.fig = Figure(figsize=(6, 4), dpi=90); self.ax_w = self.fig.add_axes([0.09, 0.62, 0.88, 0.33]); self.ax_s = self.fig.add_axes([0.09, 0.1, 0.88, 0.40])
        self.canvas = FigureCanvasTkAgg(self.fig, R["live_plots"]); self.canvas.get_tk_widget().pack(fill="both", expand=True)
        m = R["meters"]
        self.level = ttk.Progressbar(m, maximum=100); self.level.pack(fill="x", padx=6, pady=6)
        self.lbl_levels = ttk.Label(m, text="peak -- | rms --"); self.lbl_levels.pack()
        self.lbl_clip = tk.Label(m, text="NO CLIP", bg="#1e8449", fg="white"); self.lbl_clip.pack(fill="x", padx=6, pady=4)
        self.lbl_sii = tk.Label(m, text="SII --", font=("TkDefaultFont", 34, "bold")); self.lbl_sii.pack(pady=8)
        self.lbl_rating = ttk.Label(m, text=""); self.lbl_rating.pack()
        self.lbl_grade = tk.Label(m, text="Validity: --", fg="white", bg="#7f8c8d"); self.lbl_grade.pack(fill="x", padx=6, pady=6)
        self.lbl_live = ttk.Label(m, text="Live estimate: -- (standard speech vs current noise)", wraplength=260); self.lbl_live.pack()
        ab = R["action_bar"]
        self.gated["calibrate"] = b = ttk.Button(ab, text="Auto-configure", command=self.auto_configure); b.pack(side="left", padx=4)
        self.mode = tk.StringVar(value="measured"); self.effort = tk.StringVar(value="normal")
        ttk.Combobox(ab, textvariable=self.mode, values=["measured", "standard"], width=9, state="readonly").pack(side="left")
        ttk.Combobox(ab, textvariable=self.effort, values=list(dsp.T.EFFORT_OFFSET_DB), width=7, state="readonly").pack(side="left")
        self.dur_n, self.dur_s = tk.IntVar(value=10), tk.IntVar(value=10)
        for lab, v in (("Noise s", self.dur_n), ("Speech s", self.dur_s)):
            ttk.Label(ab, text=lab).pack(side="left", padx=2); ttk.Spinbox(ab, from_=3, to=120, textvariable=v, width=4).pack(side="left")
        self.gated["measure"] = b = ttk.Button(ab, text="Measure SII", command=self.measure); b.pack(side="left", padx=8)
        self.gated["abort"] = ttk.Button(ab, text="(abort n/a while capturing)", state="disabled")
        self.progress = ttk.Label(ab, text=""); self.progress.pack(side="left", padx=8)

    def set_profile(self):
        self.eng.set_profile(self.profile_var.get())
        pr = self.eng.profile
        self.status_add(f"[{pr.name}] expect: " + "; ".join(pr.noise_features)); [self.status_add(" - " + g) for g in pr.setup_guidance]
    def open_device(self):
        d = next(d for d in self.devices if d["name"] == self.dev_var.get())
        self.eng.location, self.eng.notes = self.loc.get(), self.note.get()
        mic = self.eng.open_device(d, mic_class_override=self.mic_override.get() or None)
        self.refresh_hardware(); self.status_add(f"Mic class: {mic['class']}"); [self.status_add("! " + c) for c in mic["caveats"]]
    def toggle_monitor(self):
        if not self.eng.source: return messagebox.showinfo("Device", "Select an input device first.")
        self.monitoring = not self.monitoring
        if self.monitoring:
            def loop():
                while self.monitoring:
                    r = self.eng.monitor_step(0.3)
                    if r: self.ui_q.put(("mon", r))
                    else: time.sleep(0.05)
            threading.Thread(target=loop, daemon=True).start()
    def on_monitor(self, r):
        a = r["analysis"]; x = r["x"]
        self.level["value"] = max(0, min(100, (a.rms_dbfs + 90) / 90 * 100))
        self.lbl_levels.config(text=f"peak {a.peak_dbfs:.1f} dBFS | rms {a.rms_dbfs:.1f} dBFS" + (f" | LAeq {a.laeq_db:.1f} dB" if a.calibrated else ""))
        bad = a.clip_count > 0 or a.peak_dbfs > -3
        self.lbl_clip.config(text="CLIPPING" if a.clip_count else ("NEAR CLIP" if bad else "NO CLIP"), bg="#c0392b" if bad else "#1e8449")
        self.ax_w.clear(); self.ax_w.plot(x[::max(1, len(x) // 800)], lw=0.6); self.ax_w.set_ylim(-1, 1); self.ax_w.set_ylabel("amp")
        self.ax_s.clear(); self.ax_s.bar(range(18), a.mean_levels, color="#2e86c1"); self.ax_s.set_xticks(range(18)); self.ax_s.set_xticklabels([str(f) for f in dsp.T.FREQS], rotation=70, fontsize=6)
        self.ax_s.set_ylabel("dB SPL" if a.calibrated else "dBFS (uncal.)"); self.canvas.draw_idle()
        self.lbl_live.config(text="Live estimate: " + (f"{r['live_sii']:.2f}" if r["live_sii"] is not None else "-- (uncalibrated)") + " (standard speech vs current noise)")
    def auto_configure(self):
        if not self.eng.source: return
        def done(res):
            p, adv = res; self.status_add(f"Auto params: fs={p['sample_rate']} nfft={p['nfft']}"); [self.status_add("> " + a) for a in adv]
        self.task(self.eng.auto_configure, done)
    def measure(self):
        if not self.eng.source: return messagebox.showinfo("Device", "Select an input device first.")
        was = self.monitoring; self.monitoring = False; time.sleep(0.4)
        self.eng.location, self.eng.notes = self.loc.get(), self.note.get()
        def done(r):
            self.monitoring = False
            self.lbl_sii.config(text=f"{r['sii']:.2f}"); self.lbl_rating.config(text=f"{r['rating']} | SNR {r['snr_db']:.1f} dB")
            col = {"INVALID": "#c0392b", "SCREENING": "#d68910", "INDICATIVE": "#2471a3", "REFERENCE": "#1e8449"}[r["grade"]]
            self.lbl_grade.config(text="Validity: " + r["grade"], bg=col); self.progress.config(text="")
            for f in r["flags"]: self.status_add(f"[{f['severity']}] {f['message']}")
            self.refresh_bands(r); self.refresh_history()
        self.task(lambda: self.eng.measure(self.dur_n.get(), self.dur_s.get(), self.mode.get(), self.effort.get(),
                                           lambda m: self.ui_q.put(("prog", m))), done)

    # ---------- screen 2: hardware & calibration
    def build_hardware(self):
        R, e = self.screens["hardware"], self.eng
        ttk.Label(R["host_panel"], text="\n".join(f"{k}: {v}" for k, v in e.host.items()), justify="left").pack(anchor="w", padx=6)
        dp = R["device_panel"]; self.lbl_dev = ttk.Label(dp, text="No device open", wraplength=420, justify="left"); self.lbl_dev.pack(anchor="w", padx=6)
        self.badge = tk.Label(dp, text="Mic class: --", fg="white", bg="#7f8c8d", padx=8); self.badge.pack(anchor="w", padx=6, pady=4)
        self.mic_override = tk.StringVar(); ttk.Label(dp, text="Override class (applies on next device open):").pack(anchor="w", padx=6)
        ttk.Combobox(dp, textvariable=self.mic_override, values=["", "BUILTIN", "USB_CONDENSER", "USB_MEASUREMENT"], width=18, state="readonly").pack(anchor="w", padx=6)
        cp = R["calibration_panel"]
        self.sens, self.vfs, self.ref_lvl, self.ref_hz, self.cal_note = (tk.StringVar(value=v) for v in ("", "1.0", "94", "1000", ""))
        for r_, (lab, v) in enumerate((("Sensitivity mV/Pa", self.sens), ("Interface full-scale V peak", self.vfs), ("Calibrator dB SPL", self.ref_lvl),
                                       ("Calibrator Hz", self.ref_hz), ("Gain setting note", self.cal_note))):
            ttk.Label(cp, text=lab).grid(row=r_, column=0, sticky="w", padx=4); ttk.Entry(cp, textvariable=v, width=14).grid(row=r_, column=1)
        ttk.Button(cp, text="Apply sensitivity", command=self.apply_sens).grid(row=0, column=2, padx=4)
        ttk.Button(cp, text="Load FR file...", command=self.load_fr).grid(row=1, column=2, padx=4)
        ttk.Button(cp, text="Run reference-tone calibration", command=self.run_tone_cal).grid(row=2, column=2, columnspan=2, padx=4)
        self.lbl_cal = ttk.Label(cp, text="Calibration: none", wraplength=420); self.lbl_cal.grid(row=5, column=0, columnspan=4, sticky="w", padx=4, pady=6)
        op = R["orientation_panel"]
        self.orient_out = tk.Text(op, height=8, wrap="word", state="disabled")
        for t, f in (("Wind / handling check", self.do_wind), ("Axis check: capture 0 deg", lambda: self.capture_pos("axis0")), ("Axis check: capture 90 deg", lambda: self.capture_pos("axis90")),
                     ("Distance: capture near (1 m)", lambda: self.capture_pos("near")), ("Distance: capture far (2 m)", lambda: self.capture_pos("far"))):
            ttk.Button(op, text=t, command=f).pack(anchor="w", padx=4, pady=1)
        self.orient_out.pack(fill="both", expand=True, padx=4); self.pos = {}
        self.warn_list = tk.Listbox(R["validity_panel"], height=6); self.warn_list.pack(fill="both", expand=True, padx=4)
    def refresh_hardware(self):
        d, m = self.eng.device, self.eng.mic
        self.lbl_dev.config(text=f"{d['name']} | API {d.get('hostapi')} | rates {self.eng.supported_rates} | active {self.eng.fs} Hz")
        txt, col = hardware.BADGES.get(m["class"], hardware.BADGES["UNKNOWN"]); self.badge.config(text="Mic class: " + txt, bg=col)
        c = self.eng.calib; ok, why = c.status(d["name"], self.eng.fs)
        self.lbl_cal.config(text=f"Calibration: {c.method}, offset {c.spl_offset_db if c.spl_offset_db is None else round(c.spl_offset_db, 2)} dB, FR file: {c.fr_file or 'none'}")
        self.warn_list.delete(0, "end")
        for w in m["caveats"] + why + ([] if c.spl_offset_db is not None else ["UNCALIBRATED - SII values are not absolute-valid."]) + (["S3.5 tables unverified."] if not dsp.T.VERIFIED else []):
            self.warn_list.insert("end", w)
    def apply_sens(self):
        try: self.eng.calibrate_sensitivity(float(self.sens.get()), float(self.vfs.get()), self.cal_note.get()); self.refresh_hardware()
        except ValueError: messagebox.showerror("Input", "Enter numeric sensitivity and full-scale voltage.")
    def load_fr(self):
        p = filedialog.askopenfilename(title="Frequency-response calibration file")
        if p:
            try: self.eng.load_fr(p); self.refresh_hardware()
            except Exception as ex: messagebox.showerror("FR file", str(ex))
    def run_tone_cal(self):
        if not self.eng.source: return messagebox.showinfo("Device", "Open a device first.")
        if not messagebox.askokcancel("Calibrator", "Attach the acoustic calibrator, switch it on, then press OK."): return
        self.monitoring = False
        def done(res):
            ok, probs, chk = res; self.refresh_hardware()
            messagebox.showinfo("Calibration", "Calibration OK" if ok else "Calibration failed:\n- " + "\n- ".join(probs))
        self.task(lambda: self.eng.calibrate_tone(float(self.ref_lvl.get()), float(self.ref_hz.get()), 6.0, "", self.cal_note.get()), done)
    def out(self, t):
        self.orient_out.config(state="normal"); self.orient_out.insert("end", t + "\n"); self.orient_out.config(state="disabled")
    def do_wind(self):
        if not self.eng.source: return
        self.task(self.eng.wind_check, lambda fl: self.out("Wind/handling: " + ("; ".join(f.message for f in fl) or "no issue detected")))
    def capture_pos(self, key):
        if not self.eng.source: return
        def done(lv):
            self.pos[key] = lv; self.out(f"captured {key}")
            if "axis0" in self.pos and "axis90" in self.pos and key.startswith("axis"): self.out(guards.axis_check(self.pos["axis0"], self.pos["axis90"])["advice"])
            if "near" in self.pos and "far" in self.pos and key in ("near", "far"): self.out(guards.distance_check(self.pos["near"], self.pos["far"])["advice"])
        self.task(self.eng.orientation_probe, done)

    # ---------- screen 3: bands
    def build_bands(self):
        R = self.screens["bands"]
        self.bfig = Figure(figsize=(5, 3.5), dpi=90); self.bax = self.bfig.add_subplot(111)
        self.bcanvas = FigureCanvasTkAgg(self.bfig, R["band_plot"]); self.bcanvas.get_tk_widget().pack(fill="both", expand=True)
        cols = ("Hz", "I", "speech", "noise", "SNR", "K", "L", "contrib")
        self.btab = ttk.Treeview(R["band_table"], columns=cols, show="headings", height=18)
        for c in cols: self.btab.heading(c, text=c); self.btab.column(c, width=62, anchor="e")
        self.btab.pack(fill="both", expand=True)
        self.stab = tk.Text(R["stability_panel"], height=8, state="disabled"); self.stab.pack(fill="both", expand=True)
        self.alog = tk.Listbox(R["adjust_log"]); self.alog.pack(fill="both", expand=True)
    def refresh_bands(self, r):
        b = r["bands"]; ax = self.bax; ax.clear(); x = np.arange(18)
        ax.plot(x, b["speech_band_db"], "g-o", label="speech"); ax.plot(x, b["noise_band_db"], "r-o", label="noise")
        ax.plot(x, np.array(b["disturbance_D_db"]) + dsp.BW_DB(), "k--", label="masking/threshold D")
        ax2 = ax.twinx(); ax2.bar(x, b["contribution"], alpha=0.25, color="b"); ax2.set_ylabel("contribution")
        ax.set_xticks(x); ax.set_xticklabels([str(f) for f in b["freqs"]], rotation=70, fontsize=6); ax.legend(fontsize=7); ax.set_ylabel("band level dB"); self.bcanvas.draw_idle()
        self.btab.delete(*self.btab.get_children())
        for i, f in enumerate(b["freqs"]):
            self.btab.insert("", "end", values=(f, f"{b['importance'][i]:.4f}", f"{b['speech_band_db'][i]:.1f}", f"{b['noise_band_db'][i]:.1f}", f"{b['band_snr_db'][i]:.1f}", f"{b['audibility_K'][i]:.2f}", f"{b['level_distortion_L'][i]:.2f}", f"{b['contribution'][i]:.4f}"))
        st = r["noise_stability"]
        t = (f"SII {r['sii']:.3f} ({r['rating']}) grade {r['grade']}\nOverall SNR {r['snr_db']:.1f} dB\nNoise LAeq {r['noise_laeq_db']:.1f} | Leq {r['noise_leq_db']:.1f}\n"
             f"Noise floor std {st['std_db']:.2f} dB, spikes {st['spike_frames']}/{st['frames']}\nPeak {r['peak_dbfs']:.1f} dBFS | overloads {r['overload_count']}\n"
             + "\n".join(f"[{f['severity']}] {f['code']}" for f in r["flags"]))
        self.stab.config(state="normal"); self.stab.delete("1.0", "end"); self.stab.insert("end", t); self.stab.config(state="disabled")
        self.alog.delete(0, "end")
        for e in S.read_events(self.eng.session.dir):
            if e["kind"] in ("parameter_change", "calibration"): self.alog.insert("end", f"{time.strftime('%H:%M:%S', time.gmtime(e['ts_utc']))} {e['kind']}: {json.dumps(e['data'])[:140]}")

    # ---------- screen 4: history & export
    def build_history(self):
        R = self.screens["history"]; fb = R["filter_bar"]
        self.q, self.fenv, self.fgrade = tk.StringVar(), tk.StringVar(), tk.StringVar()
        ttk.Label(fb, text="Search").pack(side="left", padx=4); ttk.Entry(fb, textvariable=self.q, width=24).pack(side="left")
        ttk.Combobox(fb, textvariable=self.fenv, values=[""] + list(self.eng.profiles), width=10, state="readonly").pack(side="left", padx=4)
        ttk.Combobox(fb, textvariable=self.fgrade, values=[""] + list(guards.GRADES), width=12, state="readonly").pack(side="left")
        ttk.Button(fb, text="Apply", command=self.refresh_history).pack(side="left", padx=4)
        cols = ("started", "environment", "location", "device", "mic", "n", "SII", "grade", "closed")
        self.htab = ttk.Treeview(R["session_table"], columns=cols, show="headings")
        for c in cols: self.htab.heading(c, text=c); self.htab.column(c, width=80)
        self.htab.pack(fill="both", expand=True); self.htab.bind("<<TreeviewSelect>>", lambda _: self.inspect())
        self.prov = tk.Text(R["provenance_view"], wrap="none"); self.prov.pack(fill="both", expand=True)
        eb = R["export_bar"]
        for t, f in (("Verify integrity", self.verify), ("Export JSON", lambda: self.export("json")), ("Export CSV", lambda: self.export("csv")), ("Export report", lambda: self.export("md"))):
            ttk.Button(eb, text=t, command=f).pack(side="left", padx=4)
        self.hrows = {}; self.refresh_history()
    def refresh_history(self):
        self.htab.delete(*self.htab.get_children()); self.hrows = {}
        for s in S.list_sessions(self.eng.sessions_dir, self.q.get(), self.fenv.get(), self.fgrade.get()):
            iid = self.htab.insert("", "end", values=(time.strftime("%Y-%m-%d %H:%M", time.gmtime(s["started"])), s["environment"], s["location"], s["device"], s["mic_class"], s["n_measurements"], "" if s["sii"] is None else f"{s['sii']:.2f}", s["grade"] or "", s["closed"]))
            self.hrows[iid] = s
    def sel(self):
        s = self.htab.selection(); return self.hrows.get(s[0]) if s else None
    def inspect(self):
        s = self.sel()
        if s: self.prov.delete("1.0", "end"); self.prov.insert("end", json.dumps(S.read_events(s["dir"])[0]["data"], indent=2))
    def verify(self):
        s = self.sel()
        if s: ok, pr = S.verify(s["dir"]); messagebox.showinfo("Integrity", ("VERIFIED" if ok else "FAILED") + ("\n" + "\n".join(pr) if pr else ""))
    def export(self, kind):
        s = self.sel()
        if not s: return messagebox.showinfo("Export", "Select a session.")
        p = filedialog.asksaveasfilename(defaultextension="." + kind, initialfile=f"{s['id']}.{kind}")
        if p: {"json": S.export_json, "csv": S.export_csv, "md": S.export_report}[kind](s["dir"], p)
    def on_close(self):
        self.monitoring = False; self.eng.close(); self.root.destroy()

def run(data_dir=None):
    App(data_dir).root.mainloop()
