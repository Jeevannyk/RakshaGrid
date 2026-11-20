"""Ward risk, readings, the confirmed alert, re-ping, the visit list and the flood replay.

The two routes that can send SMS (alert, re-ping) are deliberate clicks. Nothing here sends on its own.
"""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import alerting, clock, replay, silence
from ..config import Settings
from ..db.database import audit
from ..ranker.queue import build_queue
from ..risk import engine
from .routes import get_conn, get_settings

router = APIRouter()


def _ward(conn: sqlite3.Connection, ward_id: str) -> sqlite3.Row:
    ward = conn.execute("SELECT * FROM wards WHERE id = ?", (ward_id,)).fetchone()
    if ward is None:
        raise HTTPException(404, f"no ward {ward_id}")
    return ward


def _alerting(fn, *args):
    try:
        return fn(*args)
    except alerting.AlertError as exc:
        raise HTTPException(exc.status, exc.message)


# ------------------------------------------------------------------ risk
def _risk_view(conn: sqlite3.Connection, ward: sqlite3.Row) -> dict:
    """The ward's ACTUAL state (a person may have pinned it) with the engine's suggestion alongside, never in its place."""
    a = engine.assess(conn, ward)
    return {**a, "ward_id": ward["id"], "state": ward["risk_state"], "manual": bool(ward["manual"]), "suggested_state": a["state"]}


@router.get("/api/wards/{ward_id}/risk")
def get_risk(ward_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    _ward(conn, ward_id)
    engine.apply_all(conn)                       # a read must be current: replies and readings since the last refresh count
    return _risk_view(conn, _ward(conn, ward_id))


class ReadingIn(BaseModel):
    ward_id: str
    rain_mm_h: float | None = Field(default=None, ge=0, le=500)
    river_level_m: float | None = Field(default=None, ge=0, le=60)


@router.post("/api/readings")
def post_reading(body: ReadingIn, conn: sqlite3.Connection = Depends(get_conn)):
    """The coordinator types in a river or rain reading (the hub needs no internet for this)."""
    if body.rain_mm_h is None and body.river_level_m is None:
        raise HTTPException(400, "give a rain reading, a river level, or both")
    _ward(conn, body.ward_id)
    engine.add_reading(conn, body.ward_id, body.rain_mm_h, body.river_level_m, source="manual")
    engine.apply_all(conn)
    ward = _ward(conn, body.ward_id)
    return _risk_view(conn, ward)


class WardStateIn(BaseModel):
    state: str


@router.post("/api/wards/{ward_id}/state")
def post_state(ward_id: str, body: WardStateIn, conn: sqlite3.Connection = Depends(get_conn)):
    """A person sets the ward state. The risk engine then leaves this ward alone until it is returned to automatic."""
    _ward(conn, ward_id)
    state = body.state.upper()
    if state not in engine.STATES:
        raise HTTPException(400, f"state must be one of {engine.STATES}")
    engine.set_state(conn, ward_id, state, "coordinator", manual=True)
    return {"ward_id": ward_id, "state": state, "manual": True}


@router.post("/api/wards/{ward_id}/auto")
def post_auto(ward_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    """Give the ward back to the risk engine."""
    ward = _ward(conn, ward_id)
    conn.execute("UPDATE wards SET manual = 0 WHERE id = ?", (ward_id,))
    conn.commit()
    engine.apply_all(conn)
    audit(conn, "coordinator", "ward_auto", {"ward": ward_id})
    return {"ward_id": ward_id, "state": _ward(conn, ward_id)["risk_state"], "manual": False}


# ------------------------------------------------------------------ the alert
@router.get("/api/wards/{ward_id}/alert-preview")
def get_alert_preview(ward_id: str, conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    return _alerting(alerting.preview, conn, settings, ward_id)


@router.post("/api/wards/{ward_id}/alert")
def post_alert(ward_id: str, conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    """Confirm & Send Alert. The only thing that sends the ward alert."""
    return _alerting(alerting.send_alert, conn, settings, ward_id)


@router.post("/api/wards/{ward_id}/reping")
def post_reping(ward_id: str, conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    """Send the alert once more to homes that have not replied. A deliberate click, never automatic."""
    return _alerting(alerting.reping, conn, settings, ward_id)


# ------------------------------------------------------------------ the printable visit list
@router.get("/api/visit-list")
def get_visit_list(ward_id: str, conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    """The ranked list of who to visit, for a ward whose phones are not answering. Works from the registry alone."""
    _ward(conn, ward_id)
    silence.tick(conn, settings)                      # so the 'unreachable' flag is current even if nobody is polling the queue
    ward = _ward(conn, ward_id)
    rows = [q for q in build_queue(conn) if q["ward_id"] == ward_id]
    return {
        "ward": {"id": ward["id"], "name": ward["name"], "state": ward["risk_state"], "unreachable": bool(ward["unreachable"])},
        "generated_hub_time": clock.hub_now_iso(conn),
        "households": [{
            "rank": i, "id": q["id"], "name": q["name"], "age": q["age"], "flags": q["flags"], "address": q["address"],
            "landmark": q["landmark"], "phone": q["phone"], "buddy": q["buddy_name"], "reason": q["reason"], "status": q["status"],
        } for i, q in enumerate(rows, start=1)],
    }


@router.get("/visit-list/{ward_id}", include_in_schema=False)
def visit_list_page(ward_id: str, settings: Settings = Depends(get_settings)):
    return FileResponse(settings.web_dir / "app" / "visit-list.html")


# ------------------------------------------------------------------ the flood replay (no SMS)
class ReplayIn(BaseModel):
    scenario: str = "flood_replay"
    duration_s: float = Field(default=60, gt=5, le=3600)


@router.post("/api/sim/replay/start")
def start_replay(body: ReplayIn, conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    try:
        return replay.start(conn, settings, body.scenario, body.duration_s)
    except replay.ReplayError as exc:
        raise HTTPException(404, str(exc))


@router.get("/api/sim/replay")
def get_replay(conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    return {**replay.status(conn, settings), "scenarios": replay.available(settings)}


@router.post("/api/sim/replay/stop")
def stop_replay(conn: sqlite3.Connection = Depends(get_conn)):
    replay.stop(conn)
    return {"running": False}
