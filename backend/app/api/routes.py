"""HTTP endpoints: SMS in/out, the gateway webhook, and read-only registry data for the dashboard."""
import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import selfcheck
from ..config import Settings
from ..db.database import audit, connect, now_iso, set_config
from ..sms import service
from ..sms.gateway import signature_ok
from ..sms.segments import count_segments

router = APIRouter()


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_conn(request: Request):
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


# ------------------------------------------------------------------ status
@router.get("/api/health")
def health(conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    backend = service.active_backend(conn, settings)
    gateway = service.make_gateway(settings).health() if backend == "gateway" else \
        {"ok": None, "detail": "simulator mode, gateway not used"}
    if backend == "gateway":
        selfcheck.record_gateway_health(gateway)          # so the outage rule knows when the HUB is the blind one
    last_out = conn.execute("SELECT ts FROM messages WHERE direction='out' AND channel='sms' "
                            "AND delivery_status != 'failed' ORDER BY id DESC LIMIT 1").fetchone()
    return {"time": now_iso(), "backend": backend, "gateway": gateway,
            "last_real_send": last_out["ts"] if last_out else None,
            "sms_used_24h": service.sms_used_24h(conn), "sms_limit": settings.sms_daily_limit,
            "hub_can_send": selfcheck.hub_can_send(conn, settings)}


class BackendIn(BaseModel):
    backend: str = Field(pattern="^(gateway|simulator)$")


@router.post("/api/config/backend")
def set_backend(body: BackendIn, conn: sqlite3.Connection = Depends(get_conn)):
    """The demo fallback: one call flips every message between the real gateway and virtual handsets."""
    set_config(conn, "sms_backend", body.backend)
    audit(conn, "coordinator", "set_sms_backend", {"backend": body.backend})
    return {"backend": body.backend}


# ------------------------------------------------------------------ registry (read-only)
@router.get("/api/wards")
def wards(conn: sqlite3.Connection = Depends(get_conn)):
    return [dict(r) for r in conn.execute("SELECT * FROM wards ORDER BY id")]


@router.get("/api/households")
def households(conn: sqlite3.Connection = Depends(get_conn)):
    out = []
    for r in conn.execute("SELECT * FROM households ORDER BY id"):
        d = dict(r)
        d["vulnerability_flags"] = json.loads(d["vulnerability_flags"])
        out.append(d)
    return out


@router.get("/api/volunteers")
def volunteers(conn: sqlite3.Connection = Depends(get_conn)):
    return [dict(r) for r in conn.execute("SELECT * FROM volunteers ORDER BY id")]


# ------------------------------------------------------------------ offline map
@router.get("/tiles/india.pmtiles")
def map_file(settings: Settings = Depends(get_settings)):
    """The whole-India vector map. The browser reads it in small byte ranges, so the 5 GB file is never sent whole."""
    if not settings.map_file.exists():
        raise HTTPException(404, f"map file not found: {settings.map_file}")
    return FileResponse(settings.map_file, media_type="application/octet-stream")


@router.get("/api/map/info")
def map_info(settings: Settings = Depends(get_settings)):
    exists = settings.map_file.exists()
    return {"available": exists, "size_mb": round(settings.map_file.stat().st_size / 1e6) if exists else None}


# ------------------------------------------------------------------ messages
@router.get("/api/messages")
def messages(limit: int = 100, conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (min(limit, 500),)).fetchall()
    return [dict(r) for r in reversed(rows)]


class SendIn(BaseModel):
    to: str
    text: str = Field(min_length=1)


@router.post("/api/sms/send")
def send(body: SendIn, conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    """Manual send (link testing and the coordinator's own messages)."""
    return service.send_sms(conn, settings, body.to, body.text, role=None)


def real_recipients(conn: sqlite3.Connection) -> list[dict]:
    """The people whose phones are real (set in config/local.json real_phones)."""
    out = [{"id": r["id"], "name": r["name"], "phone": r["phone"], "kind": "household"}
           for r in conn.execute("SELECT id, name, phone FROM households WHERE is_simulated = 0")]
    out += [{"id": r["id"], "name": r["name"], "phone": r["phone"], "kind": "volunteer"}
            for r in conn.execute("SELECT id, name, phone FROM volunteers WHERE is_simulated = 0")]
    return out


@router.get("/api/real-recipients")
def real_recipients_info(conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    """What the 'send to all real phones' button would do, so the page can show it before anyone clicks."""
    recipients = real_recipients(conn)
    parts = count_segments(settings.broadcast_message)
    return {"message": settings.broadcast_message, "recipients": recipients,
            "sms_parts_needed": parts * len(recipients)}


@router.post("/api/sms/send-real")
def send_to_real_phones(conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    """The saved broadcast_message (from config/local.json) to every real phone. Each send obeys the daily cap."""
    recipients = real_recipients(conn)
    if not recipients:
        raise HTTPException(400, "no real phones configured: fill in real_phones in config/local.json")
    return [service.send_sms(conn, settings, r["phone"], settings.broadcast_message) for r in recipients]


class IncomingIn(BaseModel):
    from_number: str = Field(alias="from")
    text: str


@router.post("/api/sim/incoming")
def simulated_incoming(body: IncomingIn, conn: sqlite3.Connection = Depends(get_conn)):
    """A virtual handset 'replies'. Goes through the same function the real SMS webhook uses."""
    return service.handle_incoming(conn, body.from_number, body.text, channel="sim", backend="simulator")


# ------------------------------------------------------------------ gateway phone
@router.post("/webhook/gateway")
async def gateway_webhook(request: Request, settings: Settings = Depends(get_settings)):
    raw = await request.body()

    def reject(outcome: str) -> None:
        conn = connect(settings.db_path)
        try:
            service.log_gateway(conn, "?", "", raw[:40].decode("utf-8", "replace"), outcome)
        finally:
            conn.close()

    if settings.gateway_signing_key:
        ok = signature_ok(settings.gateway_signing_key, raw,
                          request.headers.get("X-Timestamp", ""), request.headers.get("X-Signature", ""))
        if not ok:
            await run_in_threadpool(reject, "rejected: wrong signing key")
            raise HTTPException(401, "bad signature")
    try:
        envelope = json.loads(raw)
    except ValueError:
        await run_in_threadpool(reject, "rejected: not JSON")
        raise HTTPException(400, "body is not JSON")
    if not isinstance(envelope, dict):
        await run_in_threadpool(reject, "rejected: not a JSON object")
        raise HTTPException(400, "body is not a JSON object")

    def process() -> str:
        conn = connect(settings.db_path)
        try:
            return service.handle_gateway_event(conn, envelope)
        finally:
            conn.close()

    return {"ok": True, "result": await run_in_threadpool(process)}


@router.get("/api/gateway/activity")
def gateway_activity(limit: int = 25, conn: sqlite3.Connection = Depends(get_conn)):
    """The newest things the gateway phone sent this hub, and what the hub did with each."""
    rows = conn.execute("SELECT id, ts, event, sender, text, outcome FROM gateway_log ORDER BY id DESC LIMIT ?",
                        (max(1, min(limit, 100)),)).fetchall()
    return [dict(r) for r in rows]


@router.post("/api/gateway/register-webhook")
def register_webhook(conn: sqlite3.Connection = Depends(get_conn), settings: Settings = Depends(get_settings)):
    """Tell the phone to call this hub for replies and delivery reports."""
    try:
        result = service.make_gateway(settings).register_webhooks(settings.webhook_url)
    except Exception as exc:
        raise HTTPException(502, f"cannot reach the gateway phone: {exc}")
    audit(conn, "coordinator", "register_webhooks", {"url": settings.webhook_url})
    return {"webhook_url": settings.webhook_url, "result": result}
