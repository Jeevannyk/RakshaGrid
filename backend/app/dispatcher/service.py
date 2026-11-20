"""Dispatch: who is nearest, send the task, close it on DONE, hand it on when a volunteer cannot.

Rules that keep this safe:
 - By default a person decides: every SMS this module sends starts from a coordinator's click (or the
   volunteer's own reply). The one exception is the automatic assigner (autoassign.py), which the coordinator
   must switch on; it calls dispatch() with `auto_ack_min` set, and every such task is marked `auto`.
 - A volunteer who says CANT, or does not answer in time, never triggers another SMS on its own here. The task
   is flagged. With automation off the coordinator reassigns it; with it on, the assigner does, after a pause.
 - One open task per volunteer at a time.
 - Buddies and residents are never sent an SMS. Buddies see their alerts on their own page.
"""
import json
import sqlite3
import threading
from datetime import datetime

from .. import clock
from ..db.database import audit
from ..geo import haversine_km
from ..ranker.queue import build_queue
from ..ranker.weights import load_weights
from ..sms import service

SMS_LIMIT_CHARS = 160
_dispatch_lock = threading.RLock()        # check-then-create must be one step: a double click must not make two tasks


class DispatchError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# ------------------------------------------------------------------ lookups
def _household(conn: sqlite3.Connection, household_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
    if row is None:
        raise DispatchError(404, f"no household {household_id}")
    return row


def _task(conn: sqlite3.Connection, task_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise DispatchError(404, f"no task {task_id}")
    return row


def open_task_for_household(conn: sqlite3.Connection, household_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM tasks WHERE household_id = ? AND status = 'open'", (household_id,)).fetchone()


def open_task_for_volunteer(conn: sqlite3.Connection, volunteer_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM tasks WHERE volunteer_id = ? AND status = 'open' ORDER BY id", (volunteer_id,)).fetchone()


def candidates(conn: sqlite3.Connection, household_id: str) -> list[dict]:
    """Every volunteer with the straight-line distance from their base to the household, nearest first."""
    h = _household(conn, household_id)
    declined = {r[0] for r in conn.execute(
        "SELECT volunteer_id FROM tasks WHERE household_id = ? AND status IN ('cant', 'timeout')", (household_id,))}
    busy = {r[0] for r in conn.execute("SELECT volunteer_id FROM tasks WHERE status = 'open'")}
    out = []
    for v in conn.execute("SELECT * FROM volunteers"):
        out.append({
            "id": v["id"], "name": v["name"], "is_simulated": bool(v["is_simulated"]),
            "distance_km": round(haversine_km(h["lat"], h["lon"], v["base_lat"], v["base_lon"]), 2),
            "busy": v["id"] in busy, "declined": v["id"] in declined, "available": bool(v["available"]),
            "eligible": bool(v["available"]) and v["id"] not in busy and v["id"] not in declined,
        })
    return sorted(out, key=lambda c: (c["distance_km"], c["id"]))


# ------------------------------------------------------------------ the task SMS
def task_text(task_id: int, h: sqlite3.Row, ward_name: str, reason: str) -> str:
    """One SMS the volunteer can act on. Kept plain ASCII (160 characters per SMS) and dropped down to fit."""
    flags = json.loads(h["vulnerability_flags"])
    who = f"{h['name']}, {h['age']}" if h["age"] else h["name"]
    if flags:
        who += f" ({flags[0].replace('_', ' ')})"
    place = ", ".join(p for p in (h["address_text"], h["landmark"]) if p)
    ward = ward_name.split(" - ")[0]
    why = reason.replace(" · ", ", ")
    for text in (
        f"TASK {task_id}: Visit {who}. {place}. {ward}. {why}. Reply DONE or CANT.",
        f"TASK {task_id}: Visit {who}. {place}. {ward}. Reply DONE or CANT.",
        f"TASK {task_id}: Visit {who}. {h['address_text']}. Reply DONE or CANT.",
    ):
        if len(text) <= SMS_LIMIT_CHARS:
            return text
    return text


def auto_task_text(task_id: int, h: sqlite3.Row, ward_name: str, ack_min: float) -> str:
    """The SMS for an automatically assigned task: it must say the volunteer has to accept it in time."""
    flags = json.loads(h["vulnerability_flags"])
    who = f"{h['name']}, {h['age']}" if h["age"] else h["name"]
    if flags:
        who += f" ({flags[0].replace('_', ' ')})"
    place = ", ".join(p for p in (h["address_text"], h["landmark"]) if p)
    ward = ward_name.split(" - ")[0]
    mins = f"{ack_min:g}"
    for text in (
        f"TASK {task_id}: Visit {who}. {place}. {ward}. Reply YES within {mins} min to accept, then DONE. CANT if unable.",
        f"TASK {task_id}: Visit {who}. {h['address_text']}. {ward}. YES within {mins} min to accept, then DONE. CANT if unable.",
        f"TASK {task_id}: Visit {who}. {h['address_text']}. YES in {mins} min, then DONE. CANT if unable.",
    ):
        if len(text) <= SMS_LIMIT_CHARS:
            return text
    return text


# ------------------------------------------------------------------ buddy alerts
def add_buddy_alert(conn: sqlite3.Connection, household_id: str, kind: str, text: str) -> None:
    conn.execute("INSERT INTO buddy_alerts(ts, household_id, kind, text) VALUES(?, ?, ?, ?)",
                 (clock.hub_now_iso(conn), household_id, kind, text))
    conn.commit()


# ------------------------------------------------------------------ dispatch
def _row_for(conn: sqlite3.Connection, household_id: str) -> dict | None:
    return next((q for q in build_queue(conn) if q["id"] == household_id), None)


def _create_task_and_notify(conn: sqlite3.Connection, settings, h: sqlite3.Row, chosen: dict,
                            auto_ack_min: float | None = None) -> dict:
    auto = auto_ack_min is not None
    volunteer = conn.execute("SELECT * FROM volunteers WHERE id = ?", (chosen["id"],)).fetchone()
    ward = conn.execute("SELECT name FROM wards WHERE id = ?", (h["ward_id"],)).fetchone()
    row = _row_for(conn, h["id"])
    reason = row["reason"] if row else ""
    now = clock.hub_now_iso(conn)

    cur = conn.execute(
        "INSERT INTO tasks(household_id, volunteer_id, created_ts, status, reason_text, distance_km, auto) "
        "VALUES(?, ?, ?, 'open', ?, ?, ?)", (h["id"], volunteer["id"], now, reason, chosen["distance_km"], int(auto)))
    task_id = cur.lastrowid
    conn.execute("UPDATE households SET status = 'DISPATCHED' WHERE id = ?", (h["id"],))
    conn.commit()

    text = auto_task_text(task_id, h, ward["name"], auto_ack_min) if auto else task_text(task_id, h, ward["name"], reason)
    notice = service.send_sms(conn, settings, volunteer["phone"], text,
                              role="volunteer", household_id=h["id"], volunteer_id=volunteer["id"])
    conn.execute("UPDATE tasks SET notice_message_id = ? WHERE id = ?", (notice["id"], task_id))
    conn.commit()

    add_buddy_alert(conn, h["id"], "DISPATCHED", f"{volunteer['name']} has been sent to {h['name']}.")
    audit(conn, "auto" if auto else "coordinator", "dispatch",
          {"task": task_id, "household": h["id"], "volunteer": volunteer["id"],
           "km": chosen["distance_km"], "sms": notice["delivery_status"]})
    return {"task_id": task_id, "volunteer": chosen, "notice": notice, "notified": notice["delivery_status"] != "failed"}


def dispatch(conn: sqlite3.Connection, settings, household_id: str, volunteer_id: str | None = None,
             auto_ack_min: float | None = None) -> dict:
    with _dispatch_lock:
        return _dispatch(conn, settings, household_id, volunteer_id, auto_ack_min)


def _dispatch(conn: sqlite3.Connection, settings, household_id: str, volunteer_id: str | None,
              auto_ack_min: float | None) -> dict:
    h = _household(conn, household_id)
    if h["status"] == "CLOSED":
        raise DispatchError(409, f"{h['name']} is already closed")
    if open_task_for_household(conn, household_id):
        raise DispatchError(409, f"a volunteer is already on the way to {h['name']}; reassign that task instead")

    cands = candidates(conn, household_id)
    if volunteer_id:
        chosen = next((c for c in cands if c["id"] == volunteer_id), None)
        if chosen is None:
            raise DispatchError(404, f"no volunteer {volunteer_id}")
        if not chosen["available"]:
            raise DispatchError(409, f"{chosen['name']} is not available")
        if chosen["busy"]:
            raise DispatchError(409, f"{chosen['name']} already has an open task")
    else:
        chosen = next((c for c in cands if c["eligible"]), None)
        if chosen is None:
            raise DispatchError(409, "no volunteer is available right now")
    return _create_task_and_notify(conn, settings, h, chosen, auto_ack_min)


def reassign(conn: sqlite3.Connection, settings, task_id: int, volunteer_id: str | None = None) -> dict:
    """Take an open task away from a volunteer who is not responding and send it to the next one."""
    with _dispatch_lock:
        return _reassign(conn, settings, task_id, volunteer_id)


def _reassign(conn: sqlite3.Connection, settings, task_id: int, volunteer_id: str | None) -> dict:
    task = _task(conn, task_id)
    if task["status"] != "open":
        raise DispatchError(409, f"task {task_id} is not open")
    h = _household(conn, task["household_id"])
    cands = [c for c in candidates(conn, h["id"]) if c["id"] != task["volunteer_id"]]
    if volunteer_id:
        chosen = next((c for c in cands if c["id"] == volunteer_id), None)
        if chosen is None or not chosen["available"] or chosen["busy"]:
            raise DispatchError(409, "that volunteer cannot take it")
    else:
        chosen = next((c for c in cands if c["eligible"]), None)
        if chosen is None:
            raise DispatchError(409, "no other volunteer is available; the task stays with the current one")
    conn.execute("UPDATE tasks SET status = 'timeout', closed_ts = ? WHERE id = ?", (clock.hub_now_iso(conn), task_id))
    # Back to "needs a volunteer" first, so the new task's reason (and its SMS) does not say "volunteer sent".
    conn.execute("UPDATE households SET status = 'ESCALATED' WHERE id = ?", (h["id"],))
    conn.commit()
    audit(conn, "coordinator", "reassign", {"from_task": task_id, "to": chosen["id"]})
    return _create_task_and_notify(conn, settings, h, chosen)


def resend_notice(conn: sqlite3.Connection, settings, task_id: int) -> dict:
    """Send the task SMS again (for example after the gateway was down). Costs one more SMS."""
    task = _task(conn, task_id)
    if task["status"] != "open":
        raise DispatchError(409, f"task {task_id} is not open")
    h = _household(conn, task["household_id"])
    volunteer = conn.execute("SELECT * FROM volunteers WHERE id = ?", (task["volunteer_id"],)).fetchone()
    ward = conn.execute("SELECT name FROM wards WHERE id = ?", (h["ward_id"],)).fetchone()
    notice = service.send_sms(conn, settings, volunteer["phone"], task_text(task_id, h, ward["name"], task["reason_text"] or ""),
                              role="volunteer", household_id=h["id"], volunteer_id=volunteer["id"])
    conn.execute("UPDATE tasks SET notice_message_id = ? WHERE id = ?", (notice["id"], task_id))
    conn.commit()
    return {"task_id": task_id, "notice": notice, "notified": notice["delivery_status"] != "failed"}


# ------------------------------------------------------------------ closing a task
def accept_task(conn: sqlite3.Connection, task_id: int) -> dict:
    """YES: the volunteer is on it. For an automatic task this stops the no-response timer. No SMS is sent."""
    task = _task(conn, task_id)
    if task["status"] != "open":
        raise DispatchError(409, f"task {task_id} is not open")
    if task["accepted_ts"] is None:
        conn.execute("UPDATE tasks SET accepted_ts = ? WHERE id = ?", (clock.hub_now_iso(conn), task_id))
        conn.commit()
        audit(conn, "volunteer", "task_accepted", {"task": task_id, "volunteer": task["volunteer_id"]})
    return dict(_task(conn, task_id))


def complete_task(conn: sqlite3.Connection, task_id: int, source: str) -> dict:
    """DONE: the volunteer (or the coordinator, when the volunteer is out of range) has been to the house."""
    task = _task(conn, task_id)
    if task["status"] != "open":
        raise DispatchError(409, f"task {task_id} is not open")
    conn.execute("UPDATE tasks SET status = 'done', closed_ts = ? WHERE id = ?", (clock.hub_now_iso(conn), task_id))
    conn.execute("UPDATE households SET status = 'CLOSED' WHERE id = ?", (task["household_id"],))
    conn.commit()
    h = _household(conn, task["household_id"])
    add_buddy_alert(conn, h["id"], "CLOSED", f"{h['name']} has been visited. The task is closed.")
    audit(conn, source, "task_done", {"task": task_id, "household": h["id"]})
    return dict(_task(conn, task_id))


def decline_task(conn: sqlite3.Connection, task_id: int) -> dict:
    """CANT: the volunteer cannot go. The household goes back to the coordinator; no SMS is sent."""
    task = _task(conn, task_id)
    if task["status"] != "open":
        raise DispatchError(409, f"task {task_id} is not open")
    conn.execute("UPDATE tasks SET status = 'cant', closed_ts = ? WHERE id = ?", (clock.hub_now_iso(conn), task_id))
    conn.execute("UPDATE households SET status = 'ESCALATED' WHERE id = ?", (task["household_id"],))
    conn.commit()
    audit(conn, "volunteer", "task_cant", {"task": task_id, "volunteer": task["volunteer_id"]})
    return dict(_task(conn, task_id))


def mark_safe(conn: sqlite3.Connection, household_id: str) -> dict:
    """A person has verified the household is safe. Only this (never an unverified text) takes someone off the list."""
    h = _household(conn, household_id)
    now = clock.hub_now_iso(conn)
    conn.execute("UPDATE tasks SET status = 'cancelled', closed_ts = ? WHERE household_id = ? AND status = 'open'",
                 (now, household_id))
    conn.execute("UPDATE households SET status = 'CLOSED' WHERE id = ?", (household_id,))
    conn.commit()
    audit(conn, "coordinator", "mark_safe", {"household": household_id})
    return {"household_id": household_id, "name": h["name"], "status": "CLOSED"}


# ------------------------------------------------------------------ listing
def _minutes_since(ts: str, now: datetime) -> float:
    return max(0.0, (now - datetime.fromisoformat(ts)).total_seconds() / 60)


def task_view(conn: sqlite3.Connection, t: sqlite3.Row, now: datetime, timeout_min: float,
              ack_min: float = 5) -> dict:
    h = conn.execute("SELECT id, name, age, ward_id, address_text, landmark, phone, buddy_name FROM households WHERE id = ?",
                     (t["household_id"],)).fetchone()
    v = conn.execute("SELECT id, name, is_simulated, token FROM volunteers WHERE id = ?", (t["volunteer_id"],)).fetchone()
    notice = conn.execute("SELECT id, delivery_status, error, channel FROM messages WHERE id = ?",
                          (t["notice_message_id"],)).fetchone() if t["notice_message_id"] else None
    waiting = _minutes_since(t["created_ts"], now) if t["status"] == "open" else None
    auto = bool(t["auto"])
    accept_left = (round(max(0.0, ack_min - waiting), 1)
                   if auto and waiting is not None and t["accepted_ts"] is None else None)
    return {
        "auto": auto, "accepted": t["accepted_ts"] is not None, "accept_left_min": accept_left,
        "id": t["id"], "status": t["status"], "created_ts": t["created_ts"], "closed_ts": t["closed_ts"],
        "distance_km": t["distance_km"], "reason": t["reason_text"],
        "waiting_min": round(waiting) if waiting is not None else None,
        "overdue": waiting is not None and waiting >= timeout_min,
        "household": dict(h), "volunteer": {"id": v["id"], "name": v["name"], "is_simulated": bool(v["is_simulated"]),
                                            "token": v["token"]},
        "notice": dict(notice) if notice else None,
    }


def list_tasks(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    from .. import autoassign                              # imported here: autoassign itself imports this module
    weights = load_weights(conn)
    now = clock.hub_now(conn)
    ack_min = autoassign.load(conn)["ack_timeout_min"]
    rows = conn.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [task_view(conn, t, now, weights["task_timeout_min"], ack_min) for t in rows]
