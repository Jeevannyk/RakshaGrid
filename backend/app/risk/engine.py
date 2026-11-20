"""The risk engine: a heuristic that suggests Normal, Watch or Critical for each ward.

Inputs are the river level and rain readings a coordinator types in (or a scripted replay supplies) and
residents' WATER reports. It works with no internet. The ETA is a straight-line projection of how fast the
river has been rising toward the ward's past flood level. It is NOT a forecast, and every screen says so.

A ward whose state was set by a person (`manual`) is left alone. Nothing here sends anything: turning a ward
Critical only makes the "Confirm & Send Alert" button appear.
"""
import sqlite3
from datetime import datetime, timedelta

from .. import clock
from ..db.database import audit
from ..ranker.weights import load_weights

STATES = ("NORMAL", "WATCH", "CRITICAL")


def add_reading(conn: sqlite3.Connection, ward_id: str, rain_mm_h: float | None, river_level_m: float | None,
                source: str = "manual", ts: str | None = None) -> int:
    """Store a reading. `ts` is hub time; it defaults to now. A replay passes the scenario's own time so that
    readings an hour apart in the story are an hour apart here, however fast the replay plays."""
    if conn.execute("SELECT 1 FROM wards WHERE id = ?", (ward_id,)).fetchone() is None:
        raise ValueError(f"no ward {ward_id}")
    cur = conn.execute("INSERT INTO readings(ts, ward_id, rain_mm_h, river_level_m, source) VALUES(?, ?, ?, ?, ?)",
                       (ts or clock.hub_now_iso(conn), ward_id, rain_mm_h, river_level_m, source))
    conn.commit()
    return cur.lastrowid


def _hours(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600


def _fmt_hours(h: float) -> str:
    if h < 1:
        return f"{round(h * 60)} min"
    return f"{h:.1f}".rstrip("0").rstrip(".") + " h"


def assess(conn: sqlite3.Connection, ward: sqlite3.Row, now: datetime | None = None) -> dict:
    """What the readings and WATER reports say about this ward right now."""
    rules = load_weights(conn)["risk_rules"]
    now = now or clock.hub_now(conn)
    past = ward["past_flood_level_m"]

    since = (now - timedelta(hours=rules["reading_window_h"])).isoformat()
    rows = conn.execute("SELECT ts, rain_mm_h, river_level_m FROM readings WHERE ward_id = ? AND ts >= ? ORDER BY ts, id",
                        (ward["id"], since)).fetchall()
    levels = [(r["ts"], r["river_level_m"]) for r in rows if r["river_level_m"] is not None]
    rains = [r["rain_mm_h"] for r in rows if r["rain_mm_h"] is not None]
    level = levels[-1][1] if levels else None
    rain = rains[-1] if rains else None

    rate = eta = None
    if len(levels) >= 2 and _hours(levels[0][0], levels[-1][0]) > 0:
        rate = (levels[-1][1] - levels[0][1]) / _hours(levels[0][0], levels[-1][0])
    if level is not None and past:
        if level >= past:
            eta = 0.0
        elif rate is not None and rate > 0:
            eta = (past - level) / rate

    water_since = (now - timedelta(hours=rules["water_window_h"])).isoformat()
    water = conn.execute(
        "SELECT COUNT(DISTINCT w.household_id) FROM water_reports w JOIN households h ON h.id = w.household_id "
        "WHERE h.ward_id = ? AND w.ts >= ?", (ward["id"], water_since)).fetchone()[0]

    critical, watch = [], []
    if eta is not None and eta <= rules["critical_eta_h"]:
        critical.append(f"the river could reach the past flood level in about {_fmt_hours(eta)}")
    if level is not None and past and level >= rules["critical_level_frac"] * past:
        critical.append(f"the river is at {level} m, over {round(rules['critical_level_frac'] * 100)}% of the past flood level ({past} m)")
    if water >= rules["water_reports_critical"]:
        critical.append(f"{water} homes report water at home")
    if eta is not None and eta <= rules["watch_eta_h"]:
        watch.append(f"the river could reach the past flood level in about {_fmt_hours(eta)}")
    if rain is not None and rain >= rules["watch_rain_mm_h"]:
        watch.append(f"heavy rain ({rain} mm/h)")

    state = "CRITICAL" if critical else "WATCH" if watch else "NORMAL"
    return {
        "state": state, "reasons": critical or watch,
        "eta_hours": round(eta, 1) if eta is not None else None,
        "rate_m_per_h": round(rate, 2) if rate is not None else None,
        "level_m": level, "rain_mm_h": rain, "water_reports": water, "past_flood_level_m": past,
        "readings": len(rows), "heuristic": True,
    }


def set_state(conn: sqlite3.Connection, ward_id: str, state: str, actor: str, manual: bool) -> None:
    ward = conn.execute("SELECT risk_state FROM wards WHERE id = ?", (ward_id,)).fetchone()
    if ward is None:
        raise ValueError(f"no ward {ward_id}")
    if state not in STATES:
        raise ValueError(f"state must be one of {STATES}")
    # A new Critical period needs a fresh confirmation, so leaving Critical forgets the old one.
    conn.execute("UPDATE wards SET risk_state = ?, manual = ?, alerted_at = CASE WHEN ? = 'CRITICAL' THEN alerted_at ELSE NULL END "
                 "WHERE id = ?", (state, int(manual), state, ward_id))
    conn.commit()
    if ward["risk_state"] != state:
        audit(conn, actor, "ward_state", {"ward": ward_id, "from": ward["risk_state"], "to": state, "manual": manual})


def apply_all(conn: sqlite3.Connection) -> None:
    """Let the engine move every ward that a person has not pinned."""
    now = clock.hub_now(conn)
    for ward in conn.execute("SELECT * FROM wards WHERE manual = 0").fetchall():
        suggested = assess(conn, ward, now)["state"]
        if suggested != ward["risk_state"]:
            set_state(conn, ward["id"], suggested, "risk_engine", manual=False)
