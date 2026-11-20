"""Automatic volunteer assignment: the main path, on by default. A coordinator can stop it (Controls page, or the
Stop button on the Overview) and can always assign or reassign by hand; a manual dispatch is never overridden.

Two hard rules:
 - REAL PHONES ARE NEVER AUTOMATIC. Only simulated households and simulated volunteers are assigned here. A real
   household (Lakshmi Amma) and a real volunteer (Rohan) are matched by hand, so automation can never spend a real SMS.
 - When a ward is CRITICAL, its vulnerable households are sent volunteers straight away, most urgent first,
   without waiting for them to go silent: in a critical ward waiting for a reply is the wrong default.

The algorithm, once per tick (the dashboard's refresh):

 1. TIMEOUT. An automatic task the volunteer has not accepted (replied YES) within `ack_timeout_min` hub
    minutes is closed as 'timeout' and its household goes back to "needs a volunteer". That volunteer is
    then left out of new automatic assignments for `cooldown_min`: someone who did not answer is probably
    not holding their phone, and the next household should not wait another five minutes on them.
    (A volunteer who replies CANT takes the same road: the household goes back to the pool.)
 2. PLAN. Take the ranked queue, highest score first. For each household that needs a volunteer (silent,
    asked for help or water, whose buddy said "needs a volunteer", or a vulnerable household in a CRITICAL
    ward; never one a buddy has checked safe, never one already being visited), give it the NEAREST volunteer
    who is free, available, has not already declined it and is not already taken by a higher-ranked household
    in this round. Stop when the free
    volunteers run out. This is a priority-first greedy match: the most urgent household always gets the
    best volunteer for it. It is not distance-optimal overall (a bipartite optimum could save some travel),
    but that would sometimes make an urgent household wait so a lower one is served nearer, and the
    ranking exists to prevent exactly that.
 2b. CAP. At most `max_auto` (3) automatic tasks are open at once, so a demo shows two or three assignments and leaves
    the rest for a person, and a real flood does not hand every volunteer to the machine.
 3. WAIT. A planned assignment is not made at once. It is shown on the dashboard with a countdown of
    `delay_s` real seconds, and each further new one waits `stagger_s` longer than the one before, so they
    arrive one after another in rank order and can be watched. Switching automation off stops them. If the plan
    changes meanwhile (a better volunteer, the household answered) the assignment is dropped or re-timed.
 4. FIRE. When the countdown ends and the assignment is still valid, the task is created and the volunteer
    gets the task SMS, exactly as a coordinator's click would, but marked `auto`.

So a household is offered to volunteer 1, then (on CANT or five silent minutes) volunteer 2, then 3, and so on,
until someone accepts or nobody is left, in which case it stays at the top of the queue for the coordinator.

A simulated volunteer answers YES by itself `sim_accept_s` seconds after being assigned (through the same code
path as a real SMS reply), so the whole loop can be shown without a phone; 0 turns that off, which is how the
5-minute timeout is demonstrated. Real volunteers always answer for themselves.
"""
import json
import math
import sqlite3
import threading
import time
from datetime import datetime

from . import clock
from .db.database import audit, get_config, set_config
from .dispatcher import service as dispatcher
from .dispatcher.service import DispatchError
from .ranker.queue import build_queue
from .sms import service as sms_service

SHIPPED = {"enabled": True, "delay_s": 10, "stagger_s": 4, "sim_accept_s": 4, "max_auto": 3,
           "ack_timeout_min": 5, "cooldown_min": 15}
DEFAULTS = dict(SHIPPED)                       # tests switch `enabled` off here, so only tests that ask for it automate
LIMITS = {"delay_s": (0, 60), "stagger_s": (0, 30), "sim_accept_s": (0, 60), "max_auto": (0, 20),
          "ack_timeout_min": (0.5, 60), "cooldown_min": (0, 240)}

_lock = threading.Lock()                       # two refreshes at once must not both plan and send
_now = time.time                               # replaced in tests so the countdown can be driven


# ------------------------------------------------------------------ settings
def load(conn: sqlite3.Connection) -> dict:
    cfg = dict(DEFAULTS)
    saved = get_config(conn, "auto_assign")
    if saved:
        cfg.update({k: v for k, v in json.loads(saved).items() if k in DEFAULTS})
    return cfg


def save(conn: sqlite3.Connection, changes: dict) -> dict:
    cfg = load(conn)
    for key, value in changes.items():
        if key not in DEFAULTS or value is None:
            continue
        if key == "enabled":
            cfg[key] = bool(value)
        else:
            low, high = LIMITS[key]
            cfg[key] = min(high, max(low, float(value)))
    set_config(conn, "auto_assign", json.dumps(cfg))
    if not cfg["enabled"]:
        conn.execute("DELETE FROM auto_pending")           # switching it off cancels anything about to happen
    conn.commit()
    return cfg


# ------------------------------------------------------------------ who needs a volunteer
def needs_volunteer(q: dict) -> bool:
    """A ranked-queue row that should be sent a volunteer. Silence alone counts (silence is a signal), but a
    buddy who has checked the home safe overrides it, and a resident's own HELP or WATER always counts. In a
    CRITICAL ward a household with any vulnerability flag counts before it has replied or gone silent."""
    status, verdict = q["status"], q.get("buddy_verdict")
    if status in ("CLOSED", "DISPATCHED"):
        return False
    if verdict == "NEED_VOLUNTEER" or status == "REPLIED_HELP":
        return True
    if verdict == "CHECKED_SAFE":
        return False
    if status in ("SILENT", "ESCALATED"):
        return True
    return q.get("ward_state") == "CRITICAL" and bool(q.get("flags")) and status in ("UNALERTED", "ALERTED")


def _minutes_between(later: datetime, earlier_iso: str) -> float:
    return (later - datetime.fromisoformat(earlier_iso)).total_seconds() / 60


def _cooling(conn: sqlite3.Connection, cfg: dict) -> set[str]:
    now = clock.hub_now(conn)
    out = set()
    for r in conn.execute("SELECT volunteer_id, closed_ts FROM tasks WHERE status = 'timeout' AND closed_ts IS NOT NULL"):
        if _minutes_between(now, r["closed_ts"]) < cfg["cooldown_min"]:
            out.add(r["volunteer_id"])
    return out


# ------------------------------------------------------------------ 1. timeouts
def _expire_unaccepted(conn: sqlite3.Connection, cfg: dict) -> None:
    now = clock.hub_now(conn)
    for t in conn.execute("SELECT * FROM tasks WHERE status = 'open' AND auto = 1 AND accepted_ts IS NULL").fetchall():
        if _minutes_between(now, t["created_ts"]) < cfg["ack_timeout_min"]:
            continue
        conn.execute("UPDATE tasks SET status = 'timeout', closed_ts = ? WHERE id = ?", (clock.hub_now_iso(conn), t["id"]))
        conn.execute("UPDATE households SET status = 'ESCALATED' WHERE id = ? AND status = 'DISPATCHED'", (t["household_id"],))
        conn.commit()
        h = conn.execute("SELECT name FROM households WHERE id = ?", (t["household_id"],)).fetchone()
        v = conn.execute("SELECT name FROM volunteers WHERE id = ?", (t["volunteer_id"],)).fetchone()
        audit(conn, "auto", "no_response", {
            "task": t["id"], "household": t["household_id"], "volunteer": t["volunteer_id"],
            "text": f"{v['name']} did not accept within {cfg['ack_timeout_min']:g} min. {h['name']} goes to the next volunteer."})


# ------------------------------------------------------------------ 2. plan
def plan(conn: sqlite3.Connection, cfg: dict) -> tuple[list[tuple[dict, dict]], int, int]:
    """(assignments in priority order as (queue row, volunteer candidate), households left without one,
    volunteers free). Pure reading: it changes nothing."""
    queue = build_queue(conn)
    has_task = {r[0] for r in conn.execute("SELECT household_id FROM tasks WHERE status = 'open'")}
    busy = {r[0] for r in conn.execute("SELECT volunteer_id FROM tasks WHERE status = 'open'")}
    cooling = _cooling(conn, cfg)
    open_auto = conn.execute("SELECT COUNT(*) FROM tasks WHERE status = 'open' AND auto = 1").fetchone()[0]
    slots = max(0, int(cfg["max_auto"]) - open_auto)
    # Real phones are never automatic: only simulated volunteers are free for automation, and only simulated
    # households are assigned. A real household or volunteer is matched by hand.
    free = [r["id"] for r in conn.execute("SELECT id FROM volunteers WHERE available = 1 AND is_simulated = 1")
            if r["id"] not in busy and r["id"] not in cooling]
    wanting = [q for q in queue if q["is_simulated"] and q["id"] not in has_task and needs_volunteer(q)]

    taken: set[str] = set()
    assigned: list[tuple[dict, dict]] = []
    for q in wanting:
        if len(taken) >= len(free) or len(assigned) >= slots:
            break
        nearest = next((c for c in dispatcher.candidates(conn, q["id"])
                        if c["eligible"] and c["is_simulated"] and c["id"] not in cooling and c["id"] not in taken), None)
        if nearest is not None:
            assigned.append((q, nearest))
            taken.add(nearest["id"])
    return assigned, len(wanting) - len(assigned), len(free) - len(taken)


# ------------------------------------------------------------------ 3 + 4. wait, then fire
def new_episode(conn: sqlite3.Connection) -> None:
    """A fresh run (hub start, scenario reset, flood replay): forget anything half-done and stop showing old events,
    so the panel only ever shows what is happening now."""
    conn.execute("DELETE FROM auto_pending")
    top = conn.execute("SELECT COALESCE(MAX(id), 0) FROM audit").fetchone()[0]
    set_config(conn, "auto_events_floor", str(top))
    conn.commit()


def _reconcile(conn: sqlite3.Connection, cfg: dict) -> None:
    """Make the pending list match the plan, starting a countdown for anything new."""
    assigned, unserved, spare = plan(conn, cfg)
    now = _now()
    pending = {r["household_id"]: r for r in conn.execute("SELECT * FROM auto_pending")}

    wanted = {q["id"] for q, _ in assigned}
    for hid in set(pending) - wanted:                                     # no longer wanted: drop it
        conn.execute("DELETE FROM auto_pending WHERE household_id = ?", (hid,))
    fresh = 0
    for q, cand in assigned:
        cur = pending.get(q["id"])
        if cur is None or cur["volunteer_id"] != cand["id"]:              # new, or a different volunteer: start the wait
            due = now + cfg["delay_s"] + fresh * cfg["stagger_s"]          # one after another, in rank order
            fresh += 1
            conn.execute("INSERT OR REPLACE INTO auto_pending(household_id, volunteer_id, distance_km, reason, created_real, due_real) "
                         "VALUES(?, ?, ?, ?, ?, ?)", (q["id"], cand["id"], cand["distance_km"], q["reason"], now, due))
    conn.commit()

    state = json.dumps({"waiting": unserved, "free": spare})
    if get_config(conn, "auto_status") != state:
        set_config(conn, "auto_status", state)
        conn.commit()


def _fire_due(conn: sqlite3.Connection, settings, cfg: dict) -> int:
    """Make every pending assignment whose countdown is up. Returns how many were made."""
    now = _now()
    made = 0
    for r in conn.execute("SELECT * FROM auto_pending WHERE due_real <= ? ORDER BY due_real, household_id", (now,)).fetchall():
        conn.execute("DELETE FROM auto_pending WHERE household_id = ?", (r["household_id"],))
        conn.commit()
        try:
            result = dispatcher.dispatch(conn, settings, r["household_id"], r["volunteer_id"], auto_ack_min=cfg["ack_timeout_min"])
        except DispatchError as exc:                                      # something changed while it waited
            audit(conn, "auto", "skipped", {"household": r["household_id"], "volunteer": r["volunteer_id"],
                                            "text": f"Assignment dropped: {exc.message}"})
            continue
        made += 1
        h = conn.execute("SELECT name FROM households WHERE id = ?", (r["household_id"],)).fetchone()
        if cfg["sim_accept_s"] > 0 and result["volunteer"]["is_simulated"]:    # a simulated volunteer will say YES shortly
            conn.execute("UPDATE tasks SET accept_due_real = ? WHERE id = ?", (_now() + cfg["sim_accept_s"], result["task_id"]))
            conn.commit()
        audit(conn, "auto", "assigned", {
            "task": result["task_id"], "household": r["household_id"], "volunteer": r["volunteer_id"],
            "text": f"{result['volunteer']['name']} ({r['distance_km']} km) was sent to {h['name']}."})
    return made


def _sim_accept(conn: sqlite3.Connection) -> None:
    """Simulated volunteers reply YES once their short delay is up, by the same path as a real SMS reply."""
    now = _now()
    due = conn.execute(
        "SELECT t.id, v.phone, v.name AS volunteer, h.name AS household FROM tasks t "
        "JOIN volunteers v ON v.id = t.volunteer_id JOIN households h ON h.id = t.household_id "
        "WHERE t.status = 'open' AND t.auto = 1 AND t.accepted_ts IS NULL AND v.is_simulated = 1 "
        "AND t.accept_due_real IS NOT NULL AND t.accept_due_real <= ?", (now,)).fetchall()
    for t in due:
        sms_service.handle_incoming(conn, t["phone"], "YES", channel="sim", backend="simulator")
        conn.execute("UPDATE tasks SET accept_due_real = NULL WHERE id = ?", (t["id"],))
        conn.commit()
        audit(conn, "auto", "accepted", {"task": t["id"], "text": f"{t['volunteer']} accepted and is on the way to {t['household']}."})


def step(conn: sqlite3.Connection, settings) -> None:
    """Called from the hub's tick. Does nothing at all while automation is switched off."""
    cfg = load(conn)
    if not cfg["enabled"]:
        return
    if not _lock.acquire(blocking=False):                                 # another refresh is already doing this
        return
    try:
        _sim_accept(conn)
        _expire_unaccepted(conn, cfg)
        _reconcile(conn, cfg)
        _fire_due(conn, settings, cfg)
    finally:
        _lock.release()


def send_now(conn: sqlite3.Connection, settings) -> int:
    """The coordinator does not want to wait out the countdown: plan, then make every pending assignment now."""
    cfg = load(conn)
    if not cfg["enabled"]:
        raise ValueError("Auto-assign is stopped")
    with _lock:
        _expire_unaccepted(conn, cfg)
        _reconcile(conn, cfg)
        conn.execute("UPDATE auto_pending SET due_real = ?", (_now(),))
        conn.commit()
        return _fire_due(conn, settings, cfg)


# ------------------------------------------------------------------ what the dashboard shows
def state(conn: sqlite3.Connection) -> dict:
    cfg = load(conn)
    now = _now()
    pending = []
    for r in conn.execute(
            "SELECT p.*, h.name AS household, v.name AS volunteer, v.is_simulated AS simulated FROM auto_pending p "
            "JOIN households h ON h.id = p.household_id JOIN volunteers v ON v.id = p.volunteer_id ORDER BY p.due_real"):
        total = max(1, math.ceil((r["due_real"] - r["created_real"]) if r["created_real"] else cfg["delay_s"]))
        pending.append({"household_id": r["household_id"], "household": r["household"], "volunteer_id": r["volunteer_id"],
                        "volunteer": r["volunteer"], "is_simulated": bool(r["simulated"]), "distance_km": r["distance_km"],
                        "reason": r["reason"], "seconds_left": max(0, math.ceil(r["due_real"] - now)), "total_s": total})
    status = json.loads(get_config(conn, "auto_status", "{}") or "{}")
    recent = []
    floor = int(get_config(conn, "auto_events_floor", "0") or 0)
    for r in conn.execute("SELECT id, ts, action, details FROM audit WHERE actor = 'auto' AND action != 'dispatch' "
                          "AND id > ? ORDER BY id DESC LIMIT 8", (floor,)):
        d = json.loads(r["details"]) if r["details"] else {}
        recent.append({"id": r["id"], "ts": r["ts"], "action": r["action"], "text": d.get("text", r["action"])})
    open_auto = conn.execute("SELECT COUNT(*) FROM tasks WHERE status = 'open' AND auto = 1").fetchone()[0]
    return {**cfg, "open_auto": open_auto, "pending": pending, "waiting": status.get("waiting", 0) if cfg["enabled"] else 0,
            "free_volunteers": status.get("free", 0) if cfg["enabled"] else 0, "recent": recent}
