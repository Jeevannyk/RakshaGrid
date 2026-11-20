"""Can the hub itself still send? Without this, a broken gateway makes every home look silent.

"WARD UNREACHABLE" means the ward's homes are not answering. "HUB CAN'T SEND" means the hub is the blind
one. They are different problems, and the second must never be reported as the first.
"""
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from .config import Settings
from .sms import service

_FRESH_S = 60                       # a gateway health answer older than this is not trusted
_state = {"ok": None, "seen": 0.0, "detail": ""}


def record_gateway_health(result: dict) -> None:
    """Remember the last answer from the gateway phone (the health check calls this)."""
    _state.update(ok=result.get("ok"), seen=time.time(), detail=result.get("detail", ""))


def reset() -> None:
    _state.update(ok=None, seen=0.0, detail="")


def hub_can_send(conn: sqlite3.Connection, settings: Settings) -> dict:
    """{"can_send": bool, "problem": str | None}. In practice mode nothing real is sent, so nothing can fail."""
    if service.active_backend(conn, settings) != "gateway":
        return {"can_send": True, "problem": None}
    if _state["ok"] is False and time.time() - _state["seen"] < _FRESH_S:
        return {"can_send": False, "problem": _state["detail"] or "the gateway phone is not reachable"}
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="seconds")
    last = conn.execute("SELECT delivery_status FROM messages WHERE direction = 'out' AND channel = 'sms' AND ts >= ? "
                        "ORDER BY id DESC LIMIT 3", (cutoff,)).fetchall()
    if len(last) == 3 and all(r["delivery_status"] == "failed" for r in last):
        return {"can_send": False, "problem": "the last 3 SMS the hub tried to send all failed"}
    return {"can_send": True, "problem": None}
