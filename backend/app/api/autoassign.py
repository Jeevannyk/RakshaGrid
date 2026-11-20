"""Switch automatic volunteer assignment on and off, and see what it is about to do."""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import autoassign
from ..config import Settings
from ..db.database import audit
from .routes import get_conn, get_settings

router = APIRouter()


@router.get("/api/autoassign")
def get_state(conn: sqlite3.Connection = Depends(get_conn)):
    return autoassign.state(conn)


class AutoIn(BaseModel):
    enabled: bool | None = None
    delay_s: float | None = Field(default=None, ge=0, le=60)
    stagger_s: float | None = Field(default=None, ge=0, le=30)
    sim_accept_s: float | None = Field(default=None, ge=0, le=60)
    max_auto: int | None = Field(default=None, ge=0, le=20)
    ack_timeout_min: float | None = Field(default=None, ge=0.5, le=60)
    cooldown_min: float | None = Field(default=None, ge=0, le=240)


@router.put("/api/autoassign")
def put_settings(body: AutoIn, conn: sqlite3.Connection = Depends(get_conn)):
    changes = body.model_dump(exclude_none=True)
    autoassign.save(conn, changes)
    audit(conn, "coordinator", "set_auto_assign", changes)
    return autoassign.state(conn)


@router.post("/api/autoassign/send-now")
def send_now(conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    """Skip the countdown: make every pending assignment immediately."""
    try:
        sent = autoassign.send_now(conn, settings)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    audit(conn, "coordinator", "auto_send_now", {"sent": sent})
    return {"sent": sent, **autoassign.state(conn)}
