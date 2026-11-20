"""Real SMS through the Android gateway phone (SMS Gateway for Android, Local Server mode).

The phone runs a small HTTP server. The laptop reaches it over USB (adb forward) and the
phone calls the laptop back through an adb reverse tunnel, so no Wi-Fi or internet is needed.
"""
import hashlib
import hmac

import httpx

from ..phones import to_e164
from .base import SendResult

WEBHOOK_EVENTS = ("sms:received", "sms:sent", "sms:delivered", "sms:failed")


class GatewayBackend:
    name = "gateway"

    def __init__(self, url: str, username: str, password: str, timeout_s: float = 10.0,
                 country_code: str = "+91", transport: httpx.BaseTransport | None = None):
        self.country_code = country_code
        # trust_env=False: never send local traffic through a system proxy.
        self.client = httpx.Client(
            base_url=url.rstrip("/"), auth=(username, password), timeout=timeout_s,
            trust_env=False, transport=transport,
        )

    def send(self, to: str, text: str) -> SendResult:
        payload = {"textMessage": {"text": text}, "phoneNumbers": [to_e164(to, self.country_code)]}
        try:
            resp = self.client.post("/message", json=payload)
            if resp.status_code == 404:                  # some app builds use the plural path
                resp = self.client.post("/messages", json=payload)
        except httpx.HTTPError as exc:
            return SendResult(ok=False, status="failed", error=f"gateway unreachable: {exc}")
        if resp.status_code >= 300:
            return SendResult(ok=False, status="failed", error=f"gateway HTTP {resp.status_code}: {resp.text[:200]}")
        try:
            gw_id = resp.json().get("id")
        except ValueError:
            gw_id = None
        return SendResult(ok=True, gw_id=gw_id, status="queued")

    def health(self) -> dict:
        """GET /webhooks proves two things at once: the phone is reachable and the login works."""
        try:
            resp = self.client.get("/webhooks", timeout=3.0)
        except httpx.HTTPError as exc:
            return {"ok": False, "detail": f"cannot reach gateway ({exc.__class__.__name__})"}
        if resp.status_code == 401:
            return {"ok": False, "detail": "gateway reached but login rejected"}
        if resp.status_code >= 300:
            return {"ok": False, "detail": f"gateway answered HTTP {resp.status_code}"}
        return {"ok": True, "detail": "gateway reachable", "webhooks": resp.json()}

    def register_webhooks(self, webhook_url: str) -> list[str]:
        """Make the phone call this hub for replies and delivery reports. Safe to run repeatedly."""
        existing = self.client.get("/webhooks")
        have = set()
        if existing.status_code < 300 and isinstance(existing.json(), list):
            have = {(w.get("url"), w.get("event")) for w in existing.json()}
        results = []
        for event in WEBHOOK_EVENTS:
            if (webhook_url, event) in have:
                results.append(f"{event}: already registered")
                continue
            r = self.client.post("/webhooks", json={"url": webhook_url, "event": event})
            results.append(f"{event}: HTTP {r.status_code}")
        return results


def signature_ok(signing_key: str, raw_body: bytes, timestamp: str, signature: str) -> bool:
    """Verifies the app's HMAC-SHA256 over body + timestamp (only when a signing key is configured)."""
    expected = hmac.new(signing_key.encode(), raw_body + timestamp.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")
