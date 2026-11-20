"""Every number the ranking uses. These are starting values to tune, not proven ones.

Overrides live in the database (config key "ranking_weights", JSON), so they can be changed
without editing code. Anything not overridden keeps the value below.
"""
import copy
import json
import math
import sqlite3

from ..db.database import get_config, set_config

DEFAULTS = {
    # V: the highest-scoring vulnerability flag counts. A household with no flag scores "other".
    "vulnerability": {"bedridden": 5, "oxygen_dependent": 5, "disabled": 4, "infant": 4, "pregnant": 4,
                      "dementia": 4, "elderly_alone": 3, "sensory_impaired": 3, "chronic_illness": 2, "other": 1},
    # Extra flags add to V: per_point x the other flags' own values, capped below 1 so that a home with more
    # flags is ordered above its tier-mates but never jumps over a tier that is a full point higher.
    "compound": {"per_point": 0.1, "cap": 0.9},
    # Age adds per_year for each year over `from_age`, capped, so it orders people with the same flags but is
    # always smaller than one flag step (0.1) and never changes a tier. No recorded age adds nothing.
    "age": {"from_age": 60, "per_year": 0.003, "cap": 0.09},
    # R: how dangerous the ward is right now.
    "risk": {"NORMAL": 1, "WATCH": 2, "CRITICAL": 4},
    # T = 1 + per_hour * min(silent_hours, cap_hours)
    "silence": {"per_hour": 0.5, "cap_hours": 6},
    # What the latest reply does to the score.
    "reply": {"HELP": 1.5, "WATER": 1.25, "SAFE": 0.3, "NEED_VOLUNTEER": 1.5, "CHECKED_SAFE": 0.5},
    # A resident's SAFE counts for this many hub-hours, then the home is treated as unchecked again.
    "safe_recheck_hours": 3,
    # Anti-prank limit on real SMS from one number.
    "limits": {"rate_max": 3, "rate_window_min": 10},
    # A task with no DONE or CANT after this many (hub) minutes is flagged so the coordinator can reassign it.
    "task_timeout_min": 15,
    # The risk engine (a heuristic, not a forecast). Levels are metres, rain is mm per hour, times are hub hours.
    "risk_rules": {"critical_eta_h": 3, "critical_level_frac": 0.9, "watch_eta_h": 6, "watch_rain_mm_h": 20,
                   "water_reports_critical": 3, "water_window_h": 3, "reading_window_h": 6},
    # Silence: no reply this many hub minutes after the alert was DELIVERED. Fragile households get half the time.
    "silence_timers": {"reping_min": 30, "silent_min": 60, "fast_flags": ["bedridden", "disabled", "oxygen_dependent"],
                       "fast_factor": 0.5},
    # One 'ward unreachable' flag when this share of the ward's alerted homes is silent or never got the alert.
    "outage": {"share": 0.6, "min_homes": 5},
}


def _merge(base: dict, over: dict) -> dict:
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        elif key in base:
            base[key] = value
    return base


def check_weights(over, base: dict = DEFAULTS, strict: bool = True, path: str = "") -> dict:
    """The valid part of `over`, shaped like `base`. Unknown keys are dropped. A wrong type, or a number that is not
    finite, negative or silly, raises ValueError when `strict` (a request) and is silently skipped when not (what is
    already stored, so one bad saved value can never break the ranking)."""
    if not isinstance(over, dict):
        if strict:
            raise ValueError(f"{path or 'weights'} must be an object")
        return {}
    out = {}
    for key, value in over.items():
        if key not in base:
            continue
        where = f"{path}.{key}" if path else str(key)
        default = base[key]
        try:
            if isinstance(default, dict):
                out[key] = check_weights(value, default, strict, where)
            elif isinstance(default, list):
                if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                    raise ValueError(f"{where} must be a list of names")
                out[key] = value
            else:
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1000:
                    raise ValueError(f"{where} must be a number from 0 to 1000")
                out[key] = value
        except ValueError:
            if strict:
                raise
    return out


def load_weights(conn: sqlite3.Connection) -> dict:
    weights = copy.deepcopy(DEFAULTS)
    saved = get_config(conn, "ranking_weights")
    if saved:
        try:
            _merge(weights, check_weights(json.loads(saved), strict=False))
        except ValueError:                                   # the stored text is not even JSON: use the defaults
            pass
    return weights


def save_weights(conn: sqlite3.Connection, overrides: dict) -> dict:
    """Merge `overrides` into the stored ones. Unknown keys are ignored; a bad value raises ValueError and saves nothing."""
    cleaned = check_weights(overrides, strict=True)
    try:
        current = check_weights(json.loads(get_config(conn, "ranking_weights", "{}") or "{}"), strict=False)
    except ValueError:
        current = {}
    _merge_deep(current, cleaned)
    set_config(conn, "ranking_weights", json.dumps(current))
    return load_weights(conn)


def _merge_deep(target: dict, over: dict) -> None:
    for key, value in over.items():
        if isinstance(value, dict):
            _merge_deep(target.setdefault(key, {}), value)
        else:
            target[key] = value
