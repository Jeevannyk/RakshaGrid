"""Silence is a signal. This is the hub's heartbeat: it marks silent homes, flags an unreachable ward, and lets
the risk engine and any running replay move on.

`tick()` runs whenever the dashboard asks for the queue (every couple of seconds). There is no background
thread, so what happens is always visible in a request. A tick sends no SMS, with one exception: the
automatic assigner (autoassign.py), which does nothing unless the coordinator has switched it on.
"""
import json
import sqlite3

from . import alerting, autoassign, clock, replay, selfcheck
from .config import Settings
from .db.database import audit
from .dispatcher import service as dispatcher
from .ranker.weights import load_weights
from .risk import engine


def _fast(flags: list[str], rules: dict) -> bool:
    return any(f in rules["fast_flags"] for f in flags)


def silent_after_min(flags: list[str], rules: dict) -> float:
    """Minutes after delivery with no reply before a home counts as silent. Fragile households get less."""
    return rules["silent_min"] * (rules["fast_factor"] if _fast(flags, rules) else 1)


def _mark_silent(conn: sqlite3.Connection, rules: dict) -> list[sqlite3.Row]:
    """Mark homes silent whose reply is overdue. Returns the homes that just turned silent."""
    newly = []
    for h in conn.execute("SELECT * FROM households WHERE status = 'ALERTED' AND last_delivered_at IS NOT NULL "
                          "AND last_reply_type IS NULL").fetchall():
        flags = json.loads(h["vulnerability_flags"])
        if alerting.minutes_since(conn, h["last_delivered_at"]) < silent_after_min(flags, rules):
            continue
        conn.execute("UPDATE households SET status = 'SILENT' WHERE id = ?", (h["id"],))
        conn.commit()
        audit(conn, "hub", "marked_silent", {"household": h["id"]})
        newly.append(h)
    return newly


def _tell_buddies(conn: sqlite3.Connection, newly: list[sqlite3.Row]) -> None:
    """Tell each newly silent home's buddy on their page (never by SMS). Wards flagged unreachable get ONE flag
    on the dashboard instead of an alarm per home, so their buddies are not alerted one by one."""
    unreachable = {r["id"] for r in conn.execute("SELECT id FROM wards WHERE unreachable = 1")}
    for h in newly:
        if h["buddy_name"] and h["ward_id"] not in unreachable:
            dispatcher.add_buddy_alert(conn, h["id"], "SILENT", f"{h['name']} has not replied to the flood alert.")


def _outage(conn: sqlite3.Connection, settings: Settings, rules: dict, outage: dict) -> None:
    """One 'ward unreachable' flag when most of a ward's alerted homes are silent or never got the alert.
    Skipped while the hub itself cannot send, otherwise every home would look silent when the hub is the blind one."""
    if not selfcheck.hub_can_send(conn, settings)["can_send"]:
        return
    for ward in conn.execute("SELECT id, unreachable FROM wards").fetchall():
        alerted = conn.execute("SELECT * FROM households WHERE ward_id = ? AND last_alert_at IS NOT NULL "
                               "AND status NOT IN ('CLOSED', 'DISPATCHED')", (ward["id"],)).fetchall()
        trouble = 0
        for h in alerted:
            if h["status"] == "SILENT":
                trouble += 1
            elif h["last_delivered_at"] is None and h["last_reply_type"] is None and \
                    alerting.minutes_since(conn, h["last_alert_at"]) >= rules["silent_min"]:
                trouble += 1                                           # never got the alert
        flagged = int(len(alerted) >= outage["min_homes"] and trouble / len(alerted) >= outage["share"])
        if flagged != ward["unreachable"]:
            conn.execute("UPDATE wards SET unreachable = ? WHERE id = ?", (flagged, ward["id"]))
            conn.commit()
            audit(conn, "hub", "ward_unreachable" if flagged else "ward_reachable",
                  {"ward": ward["id"], "silent_or_undelivered": trouble, "alerted": len(alerted)})


def tick(conn: sqlite3.Connection, settings: Settings) -> None:
    weights = load_weights(conn)
    replay.advance(conn, settings)
    engine.apply_all(conn)
    newly = _mark_silent(conn, weights["silence_timers"])
    _outage(conn, settings, weights["silence_timers"], weights["outage"])      # judge the whole ward first...
    _tell_buddies(conn, newly)                                                  # ...then decide who needs a separate alarm
    autoassign.step(conn, settings)                                             # last: it acts on the picture built above


def ward_summaries(conn: sqlite3.Connection) -> list[dict]:
    """Everything a ward card shows, in one place."""
    weights = load_weights(conn)
    out = []
    for ward in conn.execute("SELECT * FROM wards ORDER BY id").fetchall():
        homes = conn.execute("SELECT * FROM households WHERE ward_id = ? AND status != 'CLOSED'", (ward["id"],)).fetchall()
        due = len(alerting.reping_candidates(conn, ward["id"])) if ward["alerted_at"] else 0
        out.append({
            "id": ward["id"], "name": ward["name"], "risk_state": ward["risk_state"], "manual": bool(ward["manual"]),
            "unreachable": bool(ward["unreachable"]), "alerted_at": ward["alerted_at"],
            "risk": engine.assess(conn, ward),
            "households": len(homes),
            "alerted": sum(1 for h in homes if h["last_alert_at"]),
            "replied": sum(1 for h in homes if h["status"].startswith("REPLIED")),
            "waiting": sum(1 for h in homes if h["status"] == "ALERTED"),
            "silent": sum(1 for h in homes if h["status"] == "SILENT"),
            "not_delivered": sum(1 for h in homes if h["last_alert_at"] and h["last_delivered_at"] is None and h["last_reply_type"] is None),
            "dispatched": sum(1 for h in homes if h["status"] == "DISPATCHED"),
            "reping_due": due,
        })
    return out
