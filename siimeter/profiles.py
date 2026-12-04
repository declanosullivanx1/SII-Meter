"""Environment profiles: context notes and environment-specific validity thresholds."""
import json, os
from dataclasses import dataclass, asdict, field

@dataclass
class EnvironmentProfile:
    name: str
    description: str = ""
    noise_features: list = field(default_factory=list)
    setup_guidance: list = field(default_factory=list)
    min_snr_db: float = 3.0          # below -> LOW_SNR warning
    wind_lf_margin_db: float = 25.0  # 20-100 Hz level above 250-500 Hz level
    spike_db: float = 10.0           # frame above median -> noise spike
    stability_std_db: float = 4.0
    builtin: bool = True

PRESETS = {
    "home": EnvironmentProfile("home", "Domestic rooms",
        ["Room reflections / reverberation", "Appliances (fridge, washer, HVAC)", "Domestic activity, TV/music"],
        ["Place mic at listener ear position, >=1 m from walls if possible", "Run the distance check to estimate direct-vs-reverberant balance",
         "Switch off intermittent appliances or log them in notes"], 3.0, 25.0, 10.0, 4.0),
    "outdoors": EnvironmentProfile("outdoors", "Open-air locations",
        ["Wind turbulence (LF bursts)", "Traffic / aircraft", "Distant crowds", "Open-air propagation (no reverberant field)"],
        ["Use a foam/furry windshield; shelter from direct wind", "Avoid handheld use; mount on a stand", "Log wind speed and ground surface in notes"],
        3.0, 15.0, 12.0, 6.0),
    "office": EnvironmentProfile("office", "Offices and open-plan workspaces",
        ["HVAC hum and airflow", "Keyboard / equipment noise", "Nearby speech chatter (informational masking)"],
        ["Measure with HVAC in normal operation", "Position at the listener's desk height/ear position", "Note occupancy and nearby talkers"],
        3.0, 25.0, 10.0, 5.0),
}

def load_profiles(path=None):
    """Presets plus user-defined profiles from a JSON list in `path` (see config.example.json)."""
    profs = dict(PRESETS)
    if path and os.path.exists(path):
        with open(path) as fh:
            for d in json.load(fh).get("user_profiles", []):
                d = dict(d); d["builtin"] = False
                profs[d["name"]] = EnvironmentProfile(**d)
    return profs

def profile_dict(p):
    return asdict(p)
