"""The ward alert: sent only when a coordinator confirms, and only for a Critical ward.

 - Simulated households get a virtual alert (no SMS). Only households with a real phone use real SMS, and only
   while the backend is "gateway". The daily SMS cap applies to every one of them.
 - The silence clock starts when the alert is DELIVERED. A virtual alert is delivered at once; a real one starts
   the clock when the phone's delivery report arrives (see sms.service.apply_status). A home that never got the
   alert is "not delivered", never "silent".
 - A re-ping is also a deliberate click. The hub never re-sends by itself.
"""
import json
import sqlite3
from datetime import datetime

from . import clock
from .config import Settings
from .db.database import audit
from .sms import service
from .sms.segments import count_segments
from .ranker.weights import load_weights

ALERT_TEXT = "FLOOD ALERT {ward}. Reply 1=SAFE 2=HELP 3=WATER at home."
# Households a volunteer is already on the way to, or that are closed, are not alerted again.
ALERTABLE = ("UNALERTED", "ALERTED", "SILENT", "REPLIED_SAFE", "REPLIED_HELP", "ESCALATED")


class AlertError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def alert_text(ward_name: str) -> str:
    return ALERT_TEXT.format(ward=ward_name.split(" - ")[0])


def _ward(conn: sqlite3.Connection, ward_id: str) -> sqlite3.Row:
    ward = conn.execute("SELECT * FROM wards WHERE id = ?", (ward_id,)).fetchone()
    if ward is None:
        raise AlertError(404, f"no ward {ward_id}")
    return ward


def _households(conn: sqlite3.Connection, ward_id: str) -> list[sqlite3.Row]:
    marks = ",".join("?" * len(ALERTABLE))
    return conn.execute(f"SELECT * FROM households WHERE ward_id = ? AND status IN ({marks}) ORDER BY id",
                        (ward_id, *ALERTABLE)).fetchall()


def minutes_since(conn: sqlite3.Connection, ts: str | None) -> float:
    if not ts:
        return 0.0
    return max(0.0, (clock.hub_now(conn) - datetime.fromisoformat(ts)).total_seconds() / 60)


def preview(conn: sqlite3.Connection, settings: Settings, ward_id: str) -> dict:
    """What pressing Confirm would do, shown before anyone presses it."""
    ward = _ward(conn, ward_id)
    homes = _households(conn, ward_id)
    text = alert_text(ward["name"])
    live = service.active_backend(conn, settings) == "gateway"
    real = [h for h in homes if not h["is_simulated"]] if live else []
    parts = count_segments(text) * len(real)
    used = service.sms_used_24h(conn)
    return {
        "ward_id": ward_id, "ward_name": ward["name"], "state": ward["risk_state"], "text": text,
        "households": len(homes), "real_phones": [{"id": h["id"], "name": h["name"]} for h in real],
        "sms_parts": parts, "sms_used_24h": used, "sms_limit": settings.sms_daily_limit,
        "over_limit": used + parts > settings.sms_daily_limit,
        "already_alerted": bool(ward["alerted_at"]), "can_alert": ward["risk_state"] == "CRITICAL" and not ward["alerted_at"],
    }


def _send_to(conn: sqlite3.Connection, settings: Settings, homes: list[sqlite3.Row], text: str, now: str,
             fresh_round: bool) -> dict:
    out = {"households": len(homes), "delivered": 0, "waiting_for_receipt": 0, "failed": 0, "real_sent": 0, "first_error": None}
    for h in homes:
        msg = service.send_sms(conn, settings, h["phone"], text, role="resident", household_id=h["id"], purpose="alert")
        delivered = msg["delivery_status"] == "delivered"
        if msg["channel"] == "sms" and msg["delivery_status"] != "failed":
            out["real_sent"] += 1
        if msg["delivery_status"] == "failed":
            out["failed"] += 1
            out["first_error"] = out["first_error"] or msg["error"]
        elif delivered:
            out["delivered"] += 1
        else:
            out["waiting_for_receipt"] += 1
        if fresh_round:                                      # a new alert round: forget earlier replies
            conn.execute(
                "UPDATE households SET status = 'ALERTED', last_alert_at = ?, last_delivered_at = ?, last_reply_at = NULL, "
                "last_reply_type = NULL, last_reply_note = NULL, water_level = NULL, buddy_verdict = NULL, reping_count = 0 "
                "WHERE id = ?", (now, now if delivered else None, h["id"]))
        else:                                                # a re-ping: keep replies, count it, maybe it gets through now
            conn.execute("UPDATE households SET reping_count = reping_count + 1, "
                         "last_delivered_at = COALESCE(last_delivered_at, ?) WHERE id = ?", (now if delivered else None, h["id"]))
    conn.commit()
    return out


def send_alert(conn: sqlite3.Connection, settings: Settings, ward_id: str) -> dict:
    ward = _ward(conn, ward_id)
    if ward["risk_state"] != "CRITICAL":
        raise AlertError(409, f"{ward['name']} is {ward['risk_state'].title()}. Only a Critical ward is alerted.")
    if ward["alerted_at"]:
        raise AlertError(409, "The alert for this Critical period was already sent. Use Re-ping for homes that have not replied.")
    now = clock.hub_now_iso(conn)
    result = _send_to(conn, settings, _households(conn, ward_id), alert_text(ward["name"]), now, fresh_round=True)
    conn.execute("UPDATE wards SET alerted_at = ? WHERE id = ?", (now, ward_id))
    conn.commit()
    audit(conn, "coordinator", "alert_ward", {"ward": ward_id, **result})
    return {"ward_id": ward_id, "text": alert_text(ward["name"]), **result}


def reping_candidates(conn: sqlite3.Connection, ward_id: str) -> list[sqlite3.Row]:
    """Alerted homes with no reply whose re-ping time has come, and that have not been re-pinged yet."""
    rules = load_weights(conn)["silence_timers"]
    out = []
    for h in conn.execute("SELECT * FROM households WHERE ward_id = ? AND status IN ('ALERTED', 'SILENT') "
                          "AND last_alert_at IS NOT NULL AND last_reply_type IS NULL AND reping_count = 0", (ward_id,)):
        fast = any(f in rules["fast_flags"] for f in json.loads(h["vulnerability_flags"]))
        due = rules["reping_min"] * (rules["fast_factor"] if fast else 1)
        if minutes_since(conn, h["last_alert_at"]) >= due:
            out.append(h)
    return out


def reping(conn: sqlite3.Connection, settings: Settings, ward_id: str) -> dict:
    ward = _ward(conn, ward_id)
    if not ward["alerted_at"]:
        raise AlertError(409, "This ward has not been alerted yet.")
    homes = reping_candidates(conn, ward_id)
    if not homes:
        raise AlertError(409, "No home needs a re-ping right now.")
    result = _send_to(conn, settings, homes, alert_text(ward["name"]), clock.hub_now_iso(conn), fresh_round=False)
    audit(conn, "coordinator", "reping_ward", {"ward": ward_id, **result})
    return {"ward_id": ward_id, **result}
