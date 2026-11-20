"""send() and on_incoming() for the whole hub.

Routing rule: a message goes out through the real gateway phone only when the global
backend is "gateway" AND the recipient is a real person. Simulated households, simulated
volunteers and buddies (who live on a hub web page, not on a phone) stay virtual.
The global backend can be flipped to "simulator" in one call as the demo fallback.
"""
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from .. import clock
from ..config import Settings
from ..parser.parser import parse_reply
from ..db.database import audit, get_config, now_iso
from ..phones import phone_key
from .base import STATUS_RANK, SendResult
from .segments import count_segments
from .gateway import GatewayBackend
from .simulator import SimulatorBackend

_lock = threading.Lock()
# A delivery report can beat the send call's own response; remember it until the row has its gw_id.
_early_status: dict[str, tuple[str, str | None]] = {}

# Later phases register here (the parser in phase 2): fn(conn, message_row_dict) is called for every incoming message.
INCOMING_HOOKS: list[Callable[[sqlite3.Connection, dict], None]] = []


def make_gateway(settings: Settings) -> GatewayBackend:
    return GatewayBackend(settings.gateway_url, settings.gateway_username, settings.gateway_password,
                          settings.gateway_timeout_s, settings.default_country_code)


def active_backend(conn: sqlite3.Connection, settings: Settings) -> str:
    return get_config(conn, "sms_backend", settings.sms_backend) or settings.sms_backend


def sms_used_24h(conn: sqlite3.Connection) -> int:
    """Real SMS parts sent in the last rolling 24 h. Failed sends never reached the network, so they don't count."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    row = conn.execute(
        "SELECT COALESCE(SUM(segments), 0) FROM messages "
        "WHERE direction = 'out' AND channel = 'sms' AND delivery_status != 'failed' AND ts >= ?",
        (cutoff,),
    ).fetchone()
    return int(row[0])


# ------------------------------------------------------------------ who is this number?
def identify(conn: sqlite3.Connection, number: str) -> dict:
    """Match a phone number to a resident, caregiver, buddy or volunteer (None fields = unknown number)."""
    key = phone_key(number)
    who = {"role": "unknown", "household_id": None, "volunteer_id": None, "virtual": False}
    if not key:
        return who
    for h in conn.execute("SELECT id, phone, caregiver_phone, buddy_phone, is_simulated FROM households"):
        for column, role in (("phone", "resident"), ("caregiver_phone", "caregiver"), ("buddy_phone", "buddy")):
            if h[column] and phone_key(h[column]) == key:
                # A buddy has no phone in the demo (the buddy page is on the hub), so it is always virtual.
                return {"role": role, "household_id": h["id"], "volunteer_id": None,
                        "virtual": bool(h["is_simulated"]) or role == "buddy"}
    for v in conn.execute("SELECT id, phone, is_simulated FROM volunteers"):
        if v["phone"] and phone_key(v["phone"]) == key:
            return {"role": "volunteer", "household_id": None, "volunteer_id": v["id"],
                    "virtual": bool(v["is_simulated"])}
    return who


# ------------------------------------------------------------------ outgoing
def _insert_message(conn: sqlite3.Connection, **f) -> int:
    cols = ", ".join(f)
    cur = conn.execute(f"INSERT INTO messages({cols}) VALUES({', '.join('?' * len(f))})", tuple(f.values()))
    conn.commit()
    return cur.lastrowid


def get_message(conn: sqlite3.Connection, message_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone())


def send_sms(conn: sqlite3.Connection, settings: Settings, to: str, text: str,
             role: str | None = None, household_id: str | None = None,
             volunteer_id: str | None = None, purpose: str | None = None) -> dict:
    who = identify(conn, to)
    role = role or who["role"]
    household_id = household_id or who["household_id"]
    volunteer_id = volunteer_id or who["volunteer_id"]

    backend_name = active_backend(conn, settings)
    virtual = backend_name == "simulator" or who["virtual"]
    segments = count_segments(text)

    if not virtual:
        used = sms_used_24h(conn)
        if used + segments > settings.sms_daily_limit:
            # Hard stop: the SIM plan is limited, so never let the hub burn through it.
            msg_id = _insert_message(
                conn, ts=now_iso(), direction="out", channel="sms", backend="gateway", to_number=to,
                body=text, role=role, household_id=household_id, volunteer_id=volunteer_id,
                delivery_status="failed", segments=segments, purpose=purpose,
                error=f"daily SMS limit reached ({used}/{settings.sms_daily_limit} used, this needs {segments})",
            )
            audit(conn, "hub", "sms_blocked_by_limit", {"used": used, "limit": settings.sms_daily_limit})
            return get_message(conn, msg_id)

    backend = SimulatorBackend() if virtual else make_gateway(settings)

    msg_id = _insert_message(
        conn, ts=now_iso(), direction="out", channel="sim" if virtual else "sms", backend=backend.name,
        to_number=to, body=text, role=role, household_id=household_id, volunteer_id=volunteer_id,
        delivery_status="queued", segments=segments, purpose=purpose,
    )
    result: SendResult = backend.send(to, text)

    now = now_iso()
    conn.execute(
        "UPDATE messages SET gw_id = ?, delivery_status = ?, error = ?, sent_ts = ?, delivered_ts = ? WHERE id = ?",
        (result.gw_id, result.status, result.error,
         now if result.status in ("sent", "delivered") else None,
         now if result.status == "delivered" else None, msg_id),
    )
    conn.commit()

    if result.gw_id:                                   # apply a report that arrived before we had the id
        with _lock:
            early = _early_status.pop(result.gw_id, None)
        if early:
            apply_status(conn, result.gw_id, *early)
    return get_message(conn, msg_id)


def apply_status(conn: sqlite3.Connection, gw_id: str, status: str, reason: str | None = None) -> dict | None:
    """Update a message from a gateway report. Statuses only move forward; a late 'failed' never undoes 'delivered'."""
    row = conn.execute("SELECT * FROM messages WHERE gw_id = ?", (gw_id,)).fetchone()
    if row is None:
        with _lock:
            _early_status[gw_id] = (status, reason)
        return None
    current = row["delivery_status"]
    if status not in STATUS_RANK or STATUS_RANK[status] <= STATUS_RANK.get(current, 0):
        return dict(row)
    if status == "failed" and current == "delivered":
        return dict(row)
    now = now_iso()
    conn.execute(
        "UPDATE messages SET delivery_status = ?, error = COALESCE(?, error), "
        "sent_ts = CASE WHEN ? IN ('sent','delivered') AND sent_ts IS NULL THEN ? ELSE sent_ts END, "
        "delivered_ts = CASE WHEN ? = 'delivered' THEN ? ELSE delivered_ts END WHERE id = ?",
        (status, reason, status, now, status, now, row["id"]),
    )
    if status == "delivered" and row["purpose"] == "alert" and row["household_id"]:
        # The silence clock starts when the alert was DELIVERED, not when it was sent.
        conn.execute("UPDATE households SET last_delivered_at = ? WHERE id = ? AND last_delivered_at IS NULL",
                     (clock.hub_now_iso(conn), row["household_id"]))
    conn.commit()
    return get_message(conn, row["id"])


# ------------------------------------------------------------------ incoming
def handle_incoming(conn: sqlite3.Connection, number: str, text: str,
                    channel: str = "sms", backend: str = "gateway") -> dict:
    who = identify(conn, number)
    msg_id = _insert_message(
        conn, ts=now_iso(), direction="in", channel=channel, backend=backend, from_number=number,
        body=text or "", role=who["role"], household_id=who["household_id"],
        volunteer_id=who["volunteer_id"], delivery_status="received",
    )
    message = get_message(conn, msg_id)
    for hook in INCOMING_HOOKS:
        hook(conn, message)
    return get_message(conn, msg_id)              # re-read: the parser has filled in parsed_type by now


def claim_event(conn: sqlite3.Connection, envelope_id: str | None) -> bool:
    """True the first time an envelope id is seen. The gateway app re-sends events it thinks were not received."""
    if not envelope_id:
        return True
    cur = conn.execute("INSERT OR IGNORE INTO webhook_events(id, ts) VALUES(?, ?)", (envelope_id, now_iso()))
    conn.commit()
    return cur.rowcount == 1


def log_gateway(conn: sqlite3.Connection, event: str, sender: str, text: str, outcome: str) -> None:
    """Remember what the gateway phone sent the hub, and what the hub did with it. Shown on the Messages page, so
    'did the reply even arrive?' can be answered at a glance. Only the newest 200 are kept."""
    conn.execute("INSERT INTO gateway_log(ts, event, sender, text, outcome) VALUES(?, ?, ?, ?, ?)",
                 (now_iso(), event or "?", sender or "", (text or "")[:60], outcome))
    conn.execute("DELETE FROM gateway_log WHERE id <= (SELECT MAX(id) FROM gateway_log) - 200")
    conn.commit()


def _who(message: dict) -> str:
    if message["household_id"]:
        return f"{message['role']} {message['household_id']}"
    if message["volunteer_id"]:
        return f"{message['role']} {message['volunteer_id']}"
    return "an unknown number (not in the registry)"


def handle_gateway_event(conn: sqlite3.Connection, envelope: dict) -> str:
    """One webhook from the gateway app: a reply (sms:received) or a delivery report."""
    event = envelope.get("event")
    event = event if isinstance(event, str) else ""                  # the phone is trusted, the shape of its JSON is not
    p = envelope.get("payload")
    p = p if isinstance(p, dict) else {}
    sender = p.get("sender") or p.get("phoneNumber") or p.get("recipient") or ""
    sender = sender if isinstance(sender, str) else str(sender)
    text = p.get("message") or ""
    text = text if isinstance(text, str) else str(text)
    event_id = envelope.get("id")
    event_id = event_id if event_id is None or isinstance(event_id, str) else str(event_id)

    if not claim_event(conn, event_id):
        log_gateway(conn, event, sender, text, "duplicate: already handled, ignored")
        return "duplicate"

    if event == "sms:received":
        message = handle_incoming(conn, sender, text, channel="sms", backend="gateway")
        outcome = f"read as {message['parsed_type'] or 'nothing'}, from {_who(message)}"
        if message["role"] == "unknown" and parse_reply(text, "volunteer").type in ("DONE", "CANT"):
            # The usual cause: the volunteer's phone replied from a different number than the one in config/local.json
            # (a second SIM, or a different number than the task was sent to). The hub cannot tell who it is.
            outcome += ". Looks like a volunteer's DONE/CANT, but this number is not a registered volunteer's"
        log_gateway(conn, event, sender, text, outcome)
        return "received"

    if event in ("sms:sent", "sms:delivered", "sms:failed"):
        status = event.split(":")[1]
        gw_id = p.get("messageId") or p.get("id")
        if gw_id:
            reason = p.get("reason") if status == "failed" else None
            apply_status(conn, str(gw_id), status, reason if reason is None or isinstance(reason, str) else str(reason))
        log_gateway(conn, event, sender, "", f"{status} report")
        return status
    log_gateway(conn, event, sender, text, "ignored: not an event the hub uses")
    return "ignored"
