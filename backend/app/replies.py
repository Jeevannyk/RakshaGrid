"""What an incoming message does to the registry.

Registered as a hook on the SMS layer, so a real SMS from the gateway phone and a virtual handset in
the simulator take exactly the same path: store -> identify sender -> parse -> update the household.

This sends nothing. Replies cost the hub no SMS.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

from .clock import hub_now_iso
from .db.database import audit
from .dispatcher import service as dispatcher
from .parser.parser import ACCEPT, CANT, CHECKED_SAFE, DONE, HELP, NEED_VOLUNTEER, SAFE, UNKNOWN, WATER, parse_reply
from .ranker.weights import load_weights
from .sms import service

# A reply may only move a household between these states. Later states (dispatched, closed) belong to
# the dispatcher and the coordinator, so a late text can never undo them.
REPLY_CAN_CHANGE = ("UNALERTED", "ALERTED", "SILENT", "REPLIED_SAFE", "REPLIED_HELP")


def _rate_limited(conn: sqlite3.Connection, message: dict, weights: dict) -> bool:
    """Anti-prank: too many real SMS from one number in a short window. Virtual handsets are exempt."""
    if message["channel"] != "sms" or not message["from_number"]:
        return False
    limits = weights["limits"]
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=limits["rate_window_min"])).isoformat(timespec="seconds")
    count = conn.execute(
        "SELECT COUNT(*) FROM messages WHERE direction = 'in' AND channel = 'sms' AND from_number = ? AND ts >= ?",
        (message["from_number"], cutoff),
    ).fetchone()[0]
    return count > limits["rate_max"]


def apply_incoming(conn: sqlite3.Connection, message: dict) -> None:
    if message["direction"] != "in":
        return
    weights = load_weights(conn)
    role = message["role"]

    if _rate_limited(conn, message, weights):
        conn.execute("UPDATE messages SET parsed_type = 'RATE_LIMITED' WHERE id = ?", (message["id"],))
        conn.commit()
        audit(conn, "hub", "rate_limited", {"from": message["from_number"]})
        return

    parsed = parse_reply(message["body"], role)
    conn.execute("UPDATE messages SET parsed_type = ? WHERE id = ?", (parsed.type, message["id"]))
    conn.commit()
    if parsed.type == UNKNOWN:
        return                                          # kept in the log, changes nothing

    if role == "volunteer" and message["volunteer_id"] and parsed.type in (DONE, CANT, ACCEPT):
        _volunteer_reply(conn, message["volunteer_id"], parsed.type)
    elif not message["household_id"]:
        return
    elif role in ("resident", "caregiver") and parsed.type in (SAFE, HELP, WATER):
        _resident_reply(conn, message["household_id"], parsed)
    elif role == "buddy" and parsed.type in (CHECKED_SAFE, NEED_VOLUNTEER):
        conn.execute("UPDATE households SET buddy_verdict = ? WHERE id = ?", (parsed.type, message["household_id"]))
        conn.commit()
        audit(conn, "buddy", f"buddy_{parsed.type.lower()}", {"household": message["household_id"]})


def _volunteer_reply(conn: sqlite3.Connection, volunteer_id: str, kind: str) -> None:
    """YES accepts the volunteer's open task; DONE closes it; CANT hands it back. No SMS is sent for any of them."""
    task = dispatcher.open_task_for_volunteer(conn, volunteer_id)
    if task is None:
        audit(conn, "volunteer", f"{kind.lower()}_without_task", {"volunteer": volunteer_id})
        return
    if kind == ACCEPT:
        dispatcher.accept_task(conn, task["id"])
    elif kind == DONE:
        dispatcher.complete_task(conn, task["id"], "volunteer")
    else:
        dispatcher.decline_task(conn, task["id"])


def _resident_reply(conn: sqlite3.Connection, household_id: str, parsed) -> None:
    now = hub_now_iso(conn)
    new_status = "REPLIED_SAFE" if parsed.type == SAFE else "REPLIED_HELP"
    conn.execute(
        "UPDATE households SET last_reply_at = ?, last_reply_type = ?, last_reply_note = ?, "
        "water_level = CASE WHEN ? = 'WATER' THEN ? ELSE water_level END, "
        "status = CASE WHEN status IN ({}) THEN ? ELSE status END WHERE id = ?".format(
            ",".join("?" * len(REPLY_CAN_CHANGE))),
        (now, parsed.type, parsed.note or None, parsed.type, parsed.level, *REPLY_CAN_CHANGE, new_status, household_id),
    )
    if parsed.type == WATER:
        conn.execute("INSERT INTO water_reports(ts, household_id, level) VALUES(?, ?, ?)",
                     (now, household_id, parsed.level))
    conn.commit()
    audit(conn, "resident", f"reply_{parsed.type.lower()}", {"household": household_id})
    if parsed.type == HELP:                              # the buddy is told at once, on their own page (no SMS)
        name = conn.execute("SELECT name FROM households WHERE id = ?", (household_id,)).fetchone()["name"]
        dispatcher.add_buddy_alert(conn, household_id, "HELP", f"{name} has asked for help.")


def install() -> None:
    """Register the hook once, however many apps are created (tests create several)."""
    if apply_incoming not in service.INCOMING_HOOKS:
        service.INCOMING_HOOKS.append(apply_incoming)
