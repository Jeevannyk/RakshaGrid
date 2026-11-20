import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # make `app` importable

from app.config import Settings          # noqa: E402
from app.main import create_app          # noqa: E402
from app.sms import service              # noqa: E402
from app.sms.gateway import GatewayBackend  # noqa: E402

REAL_RESIDENT = "+919876500014"
REAL_VOLUNTEER = "+919876500002"


class FakeGatewayPhone:
    """Stands in for the Android app's local server: records sends and hands out ids."""

    def __init__(self):
        self.sent = []
        self.fail = False
        self.webhooks = []                      # what is registered on the "phone"

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/webhooks":
            return httpx.Response(200, json=self.webhooks)
        if request.method == "POST" and request.url.path == "/webhooks":
            body = json.loads(request.read())
            self.webhooks.append({"id": f"wh{len(self.webhooks) + 1}", **body})
            return httpx.Response(201, json={"id": self.webhooks[-1]["id"]})
        if request.method == "DELETE" and request.url.path.startswith("/webhooks/"):
            wid = request.url.path.rsplit("/", 1)[1]
            self.webhooks = [w for w in self.webhooks if w["id"] != wid]
            return httpx.Response(204)
        if request.method == "POST" and request.url.path == "/message":
            if self.fail:
                return httpx.Response(503, text="busy")
            body = request.read().decode()
            self.sent.append(body)
            return httpx.Response(202, json={"id": f"gw-{len(self.sent)}", "state": "Pending"})
        return httpx.Response(404)


@pytest.fixture(autouse=True)
def never_reach_a_real_phone(monkeypatch):
    """Safety net: the SIM allows only 100 SMS a day, so no test may ever talk to the real gateway.
    Tests that need a gateway replace this with the fake phone below."""
    def refuse(settings):
        raise RuntimeError("a test tried to reach the REAL gateway phone; use the FakeGatewayPhone fixture")
    monkeypatch.setattr(service, "make_gateway", refuse)


@pytest.fixture(autouse=True)
def automation_is_opt_in_for_tests(monkeypatch):
    """The hub ships with automatic assignment ON. Most tests exercise manual dispatch and a precise world, so
    they run with it off; the tests in test_autoassign.py switch it on (or restore the shipped default) themselves."""
    from app import autoassign
    monkeypatch.setitem(autoassign.DEFAULTS, "enabled", False)


@pytest.fixture
def phone():
    return FakeGatewayPhone()


@pytest.fixture
def client(tmp_path, phone, monkeypatch):
    settings = Settings(
        db_path=tmp_path / "test.db", sms_backend="gateway",
        real_phones={"H-014": REAL_RESIDENT, "V-02": REAL_VOLUNTEER},
        gateway_username="u", gateway_password="p",
    )
    monkeypatch.setattr(
        service, "make_gateway",
        lambda s: GatewayBackend(s.gateway_url, "u", "p", transport=httpx.MockTransport(phone.handler)),
    )
    with TestClient(create_app(settings)) as c:
        yield c
