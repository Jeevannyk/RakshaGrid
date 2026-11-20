"""Every number the ranking uses. These are starting values to tune, not proven ones.

Overrides live in the database (config key "ranking_weights", JSON), so they can be changed
without editing code. Anything not overridden keeps the value below.
"""
import copy
import json
import sqlite3

from ..db.database import get_config, set_config

DEFAULTS = {
    # V: the highest-scoring vulnerability flag counts. A household with no flag scores "other".
    "vulnerability": {"bedridden": 5, "oxygen_dependent": 5, "disabled": 4, "infant": 4, "pregnant": 4,
                      "dementia": 4, "elderly_alone": 3, "sensory_impaired": 3, "chronic_illness": 2, "other": 1},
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


def load_weights(conn: sqlite3.Connection) -> dict:
    weights = copy.deepcopy(DEFAULTS)
    saved = get_config(conn, "ranking_weights")
    if saved:
        _merge(weights, json.loads(saved))
    return weights


def save_weights(conn: sqlite3.Connection, overrides: dict) -> dict:
    """Merge `overrides` into the stored ones. Unknown keys are ignored."""
    current = json.loads(get_config(conn, "ranking_weights", "{}") or "{}")
    _merge_deep(current, overrides)
    set_config(conn, "ranking_weights", json.dumps(current))
    return load_weights(conn)


def _merge_deep(target: dict, over: dict) -> None:
    for key, value in over.items():
        if isinstance(value, dict):
            _merge_deep(target.setdefault(key, {}), value)
        else:
            target[key] = value
