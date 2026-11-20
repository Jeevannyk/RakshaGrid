"""The hub clock, with time compression for the demo.

Silence is measured in hours, but the demo lasts five minutes. The hub clock runs `scale` times
faster than real time (scale 30: two minutes of real time count as one hour) and can be jumped
forward. With scale 1 and no jump it is simply the real time.

Everything that measures silence (alert delivered, reply received) is stamped with hub time, so the
ranking stays consistent however the clock is set.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

from .db.database import get_config, set_config

_KEYS = ("clock_scale", "clock_anchor_real", "clock_anchor_hub")


def _real_now() -> datetime:
    return datetime.now(timezone.utc)


def _read(conn: sqlite3.Connection) -> tuple[float, datetime, datetime]:
    scale = float(get_config(conn, "clock_scale", "1") or 1)
    real = get_config(conn, "clock_anchor_real")
    hub = get_config(conn, "clock_anchor_hub")
    if not real or not hub:
        now = _real_now()
        return scale, now, now
    return scale, datetime.fromisoformat(real), datetime.fromisoformat(hub)


def hub_now(conn: sqlite3.Connection) -> datetime:
    scale, anchor_real, anchor_hub = _read(conn)
    if not get_config(conn, "clock_anchor_real"):
        return _real_now()
    return anchor_hub + (_real_now() - anchor_real) * scale


def hub_now_iso(conn: sqlite3.Connection) -> str:
    return hub_now(conn).isoformat(timespec="seconds")


def _store(conn: sqlite3.Connection, scale: float, anchor_real: datetime, anchor_hub: datetime) -> None:
    set_config(conn, "clock_scale", str(scale))
    set_config(conn, "clock_anchor_real", anchor_real.isoformat())
    set_config(conn, "clock_anchor_hub", anchor_hub.isoformat())


def set_scale(conn: sqlite3.Connection, scale: float) -> None:
    """Change the speed from now on, without making hub time jump."""
    if not 0 < scale <= 3600:
        raise ValueError("scale must be between 0 and 3600")
    _store(conn, scale, _real_now(), hub_now(conn))


def advance(conn: sqlite3.Connection, hours: float) -> None:
    """Jump hub time forward (the 'fast-forward silence' button)."""
    scale = float(get_config(conn, "clock_scale", "1") or 1)
    _store(conn, scale, _real_now(), hub_now(conn) + timedelta(hours=hours))


def reset(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM config WHERE key IN (?, ?, ?)", _KEYS)
    conn.commit()


def info(conn: sqlite3.Connection) -> dict:
    scale = float(get_config(conn, "clock_scale", "1") or 1)
    return {"hub_time": hub_now_iso(conn), "scale": scale, "real_time": _real_now().isoformat(timespec="seconds")}
