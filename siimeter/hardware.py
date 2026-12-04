"""Host/OS/audio-device detection and microphone classification."""
import os, platform, subprocess, sys

def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=6, shell=False).stdout.strip()
    except Exception:
        return ""

def host_model():
    s = platform.system()
    if s == "Darwin":
        return _run(["sysctl", "-n", "hw.model"]) or "unknown"
    if s == "Linux":
        def rd(n):
            try:
                return open(f"/sys/class/dmi/id/{n}").read().strip()
            except Exception:
                return ""
        return (rd("sys_vendor") + " " + rd("product_name")).strip() or "unknown"
    if s == "Windows":
        return _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).Model"]) or "unknown"
    return "unknown"

def host_info():
    return {"model": host_model(), "os": platform.system(), "os_release": platform.release(),
            "os_version": platform.version(), "machine": platform.machine(), "hostname_hash_free": True,
            "python": sys.version.split()[0], "cpu_count": os.cpu_count()}

BUILTIN_KW = ("built-in", "builtin", "internal", "macbook", "integrated", "array", "realtek", "conexant",
              "dmic", "digital mic", "hda intel", "apple", "surface", "iphone")
MEAS_KW = ("umik", "ecm8000", "earthworks", "audiomatica", "clio", "nti", "minidsp", "dayton", "behringer ecm",
           "b&k", "bruel", "g.r.a.s", "gras", "measurement", "isemcon", "svantek", "norsonic")
CONDENSER_KW = ("usb", "yeti", "blue", "rode", "at2020", "snowball", "fifine", "samson", "hyperx", "razer", "shure", "mv7", "podcaster")
BT_KW = ("bluetooth", "airpods", "hands-free", "headset", "hfp")

BUILTIN_CAVEAT = ("Built-in microphones usually apply automatic gain control, noise suppression and/or voice isolation "
                  "that cannot be disabled reliably; levels and spectra are NOT trustworthy for clinical/forensic use.")

def classify_mic(name, calibrated_measurement=False):
    n = (name or "").lower()
    caveats = []
    if any(k in n for k in BT_KW):
        cls = "BLUETOOTH"
        caveats.append("Bluetooth headset links use narrow-band codecs and DSP; unsuitable for SII measurement.")
    elif any(k in n for k in MEAS_KW):
        cls = "USB_MEASUREMENT"
    elif any(k in n for k in BUILTIN_KW):
        cls = "BUILTIN"; caveats.append(BUILTIN_CAVEAT)
    elif any(k in n for k in CONDENSER_KW):
        cls = "USB_CONDENSER"
        caveats.append("Consumer condenser: typically no traceable sensitivity or frequency-response data; results indicative only.")
    else:
        cls = "UNKNOWN"; caveats.append("Microphone class could not be determined; please select it manually.")
    if cls == "USB_MEASUREMENT" and not calibrated_measurement:
        caveats.append("Measurement microphone detected but no sensitivity/frequency-response calibration is loaded.")
    return {"class": cls, "caveats": caveats, "name": name}

BADGES = {"BUILTIN": ("Built-in", "#c0392b"), "USB_CONDENSER": ("USB condenser", "#d68910"),
          "USB_MEASUREMENT": ("USB measurement", "#1e8449"), "BLUETOOTH": ("Bluetooth", "#c0392b"), "UNKNOWN": ("Unknown", "#7f8c8d")}

def list_input_devices():
    try:
        import sounddevice as sd
    except Exception:
        return []
    out = []
    try:
        apis = sd.query_hostapis()
        default_in = sd.default.device[0]
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                out.append({"index": i, "name": d["name"], "hostapi": apis[d["hostapi"]]["name"],
                            "channels": d["max_input_channels"], "default_samplerate": d["default_samplerate"],
                            "is_default": i == default_in})
    except Exception:
        pass
    return out

SAMPLE_RATES = (48000, 44100, 96000, 32000, 22050)

def supported_rates(device_index):
    try:
        import sounddevice as sd
    except Exception:
        return []
    ok = []
    for r in SAMPLE_RATES:
        try:
            sd.check_input_settings(device=device_index, channels=1, samplerate=r)
            ok.append(r)
        except Exception:
            pass
    return ok
