"""Hub settings.

Defaults live here. Anything machine-specific (gateway login, real phone numbers)
goes in config/local.jsonc (or local.json), which is git-ignored so it never reaches the public repo.
See config/config.example.json for the keys.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # repository root


@dataclass
class Settings:
    db_path: Path = ROOT / "data" / "rakshagrid.db"
    seed_dir: Path = ROOT / "data" / "seed"
    scenario_dir: Path = ROOT / "data" / "scenarios"
    # Full-India vector map (about 5.3 GB, zoom 0-15). Too big for git; see data/maps/README.md.
    map_file: Path = ROOT / "data" / "maps" / "india.pmtiles"
    web_dir: Path = ROOT / "web"

    # "gateway" = real SMS through the Android phone, "simulator" = everything virtual.
    sms_backend: str = "simulator"
    default_country_code: str = "+91"
    # Hard stop on real SMS parts sent in any rolling 24 h (the SIM plan allows 100/day).
    sms_daily_limit: int = 80
    # The one fixed text the "send to all real phones" button sends on every click.
    broadcast_message: str = "RakshaGrid: Reply 1 if SAFE, 2 if you need HELP."

    # Android "SMS Gateway" app, Local Server mode (reached over the adb USB tunnel).
    gateway_url: str = "http://127.0.0.1:18080"
    gateway_username: str = ""
    gateway_password: str = ""
    gateway_signing_key: str = ""                       # optional HMAC key from the app
    gateway_timeout_s: float = 10.0
    # URL the PHONE calls to reach this hub (adb reverse tcp:9876 tcp:8000).
    webhook_url: str = "http://127.0.0.1:9876/webhook/gateway"

    # Real phone numbers for the demo actors, e.g. {"H-014": "+91...", "V-02": "+91..."}.
    # Only these seeded people are real; everyone else stays simulated.
    real_phones: dict = field(default_factory=dict)


_KEYS = {
    "sms_backend", "sms_daily_limit", "broadcast_message", "default_country_code", "gateway_url", "gateway_username",
    "gateway_password", "gateway_signing_key", "gateway_timeout_s", "webhook_url",
    "real_phones",
}
_PATHS = {"db_path", "seed_dir", "scenario_dir", "map_file", "web_dir"}


def load_settings(local_file: Path | None = None) -> Settings:
    """Defaults, overlaid with config/local.json (or RAKSHA_CONFIG, or local_file)."""
    s = Settings()
    default = ROOT / "config" / "local.jsonc"           # .jsonc lets editors accept the // comments
    if not default.exists():
        default = ROOT / "config" / "local.json"
    path = local_file or Path(os.environ.get("RAKSHA_CONFIG", default))
    if path.exists():
        # Lines starting with // are comments, so local.json can say what each value is for.
        text = "\n".join(ln for ln in path.read_text(encoding="utf-8").splitlines()
                         if not ln.lstrip().startswith("//"))
        data = json.loads(text)
        for k, v in data.items():
            if k in _KEYS:
                setattr(s, k, v)
            elif k in _PATHS:
                setattr(s, k, (ROOT / v) if not Path(v).is_absolute() else Path(v))
    return s
