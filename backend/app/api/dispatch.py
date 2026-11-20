"""Dispatch endpoints for the coordinator, plus the volunteer and buddy pages.

Every route that can send an SMS (dispatch, reassign, resend) is a deliberate click. Nothing here sends on its own.
"""
import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..config import Settings
from ..dispatcher import service as dispatcher
from ..dispatcher.service import DispatchError
from ..sms import service
from .routes import get_conn, get_settings

router = APIRouter()


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except DispatchError as exc:
        raise HTTPException(exc.status, exc.message)


# ------------------------------------------------------------------ coordinator
@router.get("/api/dispatch/candidates")
def get_candidates(household_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    """Volunteers for this household, nearest first, with who is free."""
    return _call(dispatcher.candidates, conn, household_id)


class DispatchIn(BaseModel):
    household_id: str
    volunteer_id: str | None = None                  # omitted: the nearest free volunteer


@router.post("/api/dispatch")
def post_dispatch(body: DispatchIn, conn: sqlite3.Connection = Depends(get_conn),
                  settings: Settings = Depends(get_settings)):
    return _call(dispatcher.dispatch, conn, settings, body.household_id, body.volunteer_id)


@router.get("/api/tasks")
def get_tasks(conn: sqlite3.Connection = Depends(get_conn)):
    return dispatcher.list_tasks(conn)


class ReassignIn(BaseModel):
    volunteer_id: str | None = None


@router.post("/api/tasks/{task_id}/reassign")
def post_reassign(task_id: int, body: ReassignIn, conn: sqlite3.Connection = Depends(get_conn),
                  settings: Settings = Depends(get_settings)):
    return _call(dispatcher.reassign, conn, settings, task_id, body.volunteer_id)


@router.post("/api/tasks/{task_id}/resend")
def post_resend(task_id: int, conn: sqlite3.Connection = Depends(get_conn),
                settings: Settings = Depends(get_settings)):
    return _call(dispatcher.resend_notice, conn, settings, task_id)


@router.post("/api/tasks/{task_id}/done")
def post_done(task_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """The coordinator records DONE (for example, the volunteer is out of range of any signal)."""
    return _call(dispatcher.complete_task, conn, task_id, "coordinator")


@router.post("/api/households/{household_id}/mark-safe")
def post_mark_safe(household_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    return _call(dispatcher.mark_safe, conn, household_id)


class VolunteerReplyIn(BaseModel):
    volunteer_id: str
    text: str = Field(min_length=1)


@router.post("/api/sim/volunteer-reply")
def sim_volunteer_reply(body: VolunteerReplyIn, conn: sqlite3.Connection = Depends(get_conn)):
    """A simulated volunteer replies DONE or CANT. Same path as a real SMS from the volunteer's phone."""
    v = conn.execute("SELECT * FROM volunteers WHERE id = ?", (body.volunteer_id,)).fetchone()
    if v is None:
        raise HTTPException(404, f"no volunteer {body.volunteer_id}")
    return service.handle_incoming(conn, v["phone"], body.text, channel="sim", backend="simulator")


# ------------------------------------------------------------------ volunteer page: /v/<token>
def _volunteer_by_token(conn: sqlite3.Connection, token: str) -> sqlite3.Row:
    v = conn.execute("SELECT * FROM volunteers WHERE token = ?", (token,)).fetchone()
    if v is None:
        raise HTTPException(404, "unknown link")
    return v


@router.get("/volunteer/{token}", include_in_schema=False)       # the clean link
@router.get("/v/{token}", include_in_schema=False)               # the short link, kept working
def volunteer_page(token: str, settings: Settings = Depends(get_settings)):
    return FileResponse(settings.web_dir / "app" / "volunteer.html")


@router.get("/api/volunteer/{token}")
def volunteer_state(token: str, conn: sqlite3.Connection = Depends(get_conn)):
    v = _volunteer_by_token(conn, token)
    task = dispatcher.open_task_for_volunteer(conn, v["id"])
    detail = None
    if task is not None:
        h = conn.execute("SELECT * FROM households WHERE id = ?", (task["household_id"],)).fetchone()
        ward = conn.execute("SELECT name FROM wards WHERE id = ?", (h["ward_id"],)).fetchone()
        detail = {
            "id": task["id"], "reason": task["reason_text"], "distance_km": task["distance_km"],
            "name": h["name"], "age": h["age"], "flags": json.loads(h["vulnerability_flags"]),
            "address": h["address_text"], "landmark": h["landmark"], "ward": ward["name"], "phone": h["phone"],
            "buddy_name": h["buddy_name"],
            "auto": bool(task["auto"]), "accepted": task["accepted_ts"] is not None,
        }
    history = [dict(r) for r in conn.execute(
        "SELECT t.id, t.status, t.closed_ts, h.name FROM tasks t JOIN households h ON h.id = t.household_id "
        "WHERE t.volunteer_id = ? AND t.status != 'open' ORDER BY t.id DESC LIMIT 10", (v["id"],))]
    return {"volunteer": {"id": v["id"], "name": v["name"]}, "task": detail, "history": history}


class PageReplyIn(BaseModel):
    text: str = Field(min_length=1)


@router.post("/api/volunteer/{token}/reply")
def volunteer_reply(token: str, body: PageReplyIn, conn: sqlite3.Connection = Depends(get_conn)):
    """YES, DONE or CANT from the volunteer's page: the same path as the same words by SMS."""
    v = _volunteer_by_token(conn, token)
    return service.handle_incoming(conn, v["phone"], body.text, channel="page", backend="page")


# ------------------------------------------------------------------ buddy page: /b/<token> (token of the household)
def _household_by_token(conn: sqlite3.Connection, token: str) -> sqlite3.Row:
    h = conn.execute("SELECT * FROM households WHERE token = ?", (token,)).fetchone()
    if h is None:
        raise HTTPException(404, "unknown link")
    return h


@router.get("/b/{token}", include_in_schema=False)
def buddy_page(token: str, settings: Settings = Depends(get_settings)):
    return FileResponse(settings.web_dir / "buddy" / "index.html")


@router.get("/api/buddy/{token}")
def buddy_state(token: str, conn: sqlite3.Connection = Depends(get_conn)):
    h = _household_by_token(conn, token)
    ward = conn.execute("SELECT name FROM wards WHERE id = ?", (h["ward_id"],)).fetchone()
    alerts = [dict(r) for r in conn.execute(
        "SELECT ts, kind, text FROM buddy_alerts WHERE household_id = ? ORDER BY id DESC LIMIT 20", (h["id"],))]
    task = dispatcher.open_task_for_household(conn, h["id"])
    return {
        "household": {"id": h["id"], "name": h["name"], "age": h["age"], "address": h["address_text"],
                      "landmark": h["landmark"], "phone": h["phone"], "ward": ward["name"],
                      "status": h["status"], "flags": json.loads(h["vulnerability_flags"])},
        "buddy_name": h["buddy_name"], "verdict": h["buddy_verdict"], "alerts": alerts,
        "volunteer_on_the_way": bool(task),
    }


@router.post("/api/buddy/{token}/reply")
def buddy_reply(token: str, body: PageReplyIn, conn: sqlite3.Connection = Depends(get_conn)):
    h = _household_by_token(conn, token)
    if not h["buddy_phone"]:
        raise HTTPException(400, "this household has no buddy")
    return service.handle_incoming(conn, h["buddy_phone"], body.text, channel="page", backend="page")
