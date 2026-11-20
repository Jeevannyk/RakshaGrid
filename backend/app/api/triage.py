"""The ranked queue and the simulator (virtual handsets, ward state, clock).

The simulator never sends an SMS. Its replies go through service.handle_incoming(), the same function
a real SMS from the gateway phone goes through, so the ranking behaves identically.
"""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import autoassign, clock, silence
from ..config import Settings
from ..db.database import audit
from ..ranker.queue import build_queue
from ..ranker.weights import load_weights, save_weights
from ..sms import service
from ..risk import engine
from .routes import get_conn, get_settings

router = APIRouter()

WARD_STATES = ("NORMAL", "WATCH", "CRITICAL")


@router.get("/api/queue")
def queue(conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    silence.tick(conn, settings)                      # marks silent homes, flags an unreachable ward, runs the risk engine
    return {"clock": clock.info(conn), "wards": silence.ward_summaries(conn), "queue": build_queue(conn)}


@router.get("/api/ranking/weights")
def get_weights(conn: sqlite3.Connection = Depends(get_conn)):
    return load_weights(conn)


@router.put("/api/ranking/weights")
def put_weights(overrides: dict, conn: sqlite3.Connection = Depends(get_conn)):
    """Tune the ranking without touching code, e.g. {"risk": {"CRITICAL": 5}}. A wrong type or a negative number is refused."""
    try:
        weights = save_weights(conn, overrides)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    audit(conn, "coordinator", "set_ranking_weights", overrides)
    return weights


# ------------------------------------------------------------------ simulator
class ReplyIn(BaseModel):
    household_id: str
    text: str = Field(min_length=1)


def _household(conn: sqlite3.Connection, household_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"no household {household_id}")
    return row


@router.post("/api/sim/reply")
def sim_resident_reply(body: ReplyIn, conn: sqlite3.Connection = Depends(get_conn)):
    """A virtual handset replies for this household (1 / 2 / 3, SAFE, HELP, WATER...)."""
    h = _household(conn, body.household_id)
    return service.handle_incoming(conn, h["phone"], body.text, channel="sim", backend="simulator")


@router.post("/api/sim/buddy-reply")
def sim_buddy_reply(body: ReplyIn, conn: sqlite3.Connection = Depends(get_conn)):
    """The household's buddy replies (CHECKED SAFE / NEED VOLUNTEER)."""
    h = _household(conn, body.household_id)
    if not h["buddy_phone"]:
        raise HTTPException(400, f"{h['name']} has no buddy registered")
    return service.handle_incoming(conn, h["buddy_phone"], body.text, channel="sim", backend="simulator")


class WardStateIn(BaseModel):
    ward_id: str
    state: str


@router.post("/api/sim/ward-state")
def sim_ward_state(body: WardStateIn, conn: sqlite3.Connection = Depends(get_conn)):
    state = body.state.upper()
    if state not in WARD_STATES:
        raise HTTPException(400, f"state must be one of {WARD_STATES}")
    if conn.execute("SELECT 1 FROM wards WHERE id = ?", (body.ward_id,)).fetchone() is None:
        raise HTTPException(404, f"no ward {body.ward_id}")
    engine.set_state(conn, body.ward_id, state, "simulator", manual=True)
    return {"ward_id": body.ward_id, "state": state}


class WardIn(BaseModel):
    ward_id: str


@router.post("/api/sim/alert")
def sim_alert_ward(body: WardIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Mark every household in the ward as alerted, with the alert delivered now. Sends NO SMS.

    (The real alert, sent by SMS after the coordinator confirms, arrives in a later phase.)
    """
    now = clock.hub_now_iso(conn)
    cur = conn.execute(
        "UPDATE households SET status = 'ALERTED', last_alert_at = ?, last_delivered_at = ?, last_reply_at = NULL, "
        "last_reply_type = NULL, last_reply_note = NULL, water_level = NULL, buddy_verdict = NULL "
        "WHERE ward_id = ? AND status IN ('UNALERTED', 'ALERTED', 'SILENT', 'REPLIED_SAFE', 'REPLIED_HELP')",
        (now, now, body.ward_id))
    conn.commit()
    audit(conn, "simulator", "alert_ward", {"ward": body.ward_id, "households": cur.rowcount})
    return {"ward_id": body.ward_id, "alerted": cur.rowcount}


class ClockIn(BaseModel):
    scale: float | None = Field(default=None, gt=0, le=3600)
    advance_hours: float | None = Field(default=None, gt=0, le=72)


@router.post("/api/sim/clock")
def sim_clock(body: ClockIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Speed the hub clock up (scale 30: two real minutes count as one hour) or jump it forward."""
    if body.scale is not None:
        clock.set_scale(conn, body.scale)
    if body.advance_hours is not None:
        clock.advance(conn, body.advance_hours)
    audit(conn, "simulator", "clock", body.model_dump(exclude_none=True))
    return clock.info(conn)


@router.post("/api/sim/reset")
def sim_reset(conn: sqlite3.Connection = Depends(get_conn)):
    """Back to a clean scenario: nobody alerted, no replies, wards Normal, clock real. Messages are kept."""
    conn.execute(
        "UPDATE households SET status = 'UNALERTED', last_alert_at = NULL, last_delivered_at = NULL, "
        "last_reply_at = NULL, last_reply_type = NULL, last_reply_note = NULL, water_level = NULL, "
        "buddy_verdict = NULL")
    conn.execute("UPDATE wards SET risk_state = 'NORMAL', unreachable = 0, manual = 0, alerted_at = NULL")
    conn.execute("UPDATE households SET reping_count = 0")
    conn.execute("DELETE FROM readings")
    conn.execute("DELETE FROM config WHERE key = 'replay'")
    conn.execute("DELETE FROM water_reports")
    conn.execute("DELETE FROM tasks")
    conn.execute("DELETE FROM buddy_alerts")
    conn.commit()
    clock.reset(conn)
    audit(conn, "simulator", "reset", None)
    autoassign.new_episode(conn)                                  # also clears anything the assigner had queued
    return {"ok": True}
