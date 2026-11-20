"""The daily SMS cap. Every send here goes to the FakeGatewayPhone, never to a real phone."""
import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.main import create_app
from app.sms import service
from app.sms.gateway import GatewayBackend
from app.sms.segments import count_segments
from conftest import REAL_RESIDENT


@pytest.fixture
def limited(tmp_path, phone, monkeypatch):
    settings = Settings(db_path=tmp_path / "t.db", sms_backend="gateway", sms_daily_limit=2,
                        real_phones={"H-014": REAL_RESIDENT})
    monkeypatch.setattr(service, "make_gateway",
                        lambda s: GatewayBackend(s.gateway_url, "u", "p", transport=httpx.MockTransport(phone.handler)))
    with TestClient(create_app(settings)) as c:
        yield c


def test_segment_counting():
    assert count_segments("FLOOD ALERT Ward 7.") == 1
    assert count_segments("a" * 160) == 1 and count_segments("a" * 161) == 2
    assert count_segments("ಪ್ರವಾಹ ಎಚ್ಚರಿಕೆ") == 1                     # short Kannada: one SMS
    assert count_segments("ಪ" * 71) == 2                                # Unicode splits at 70
    assert count_segments("ಪ" * 135) == 3                               # 67 per part once split


def test_third_real_sms_is_blocked(limited, phone):
    send = lambda t: limited.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": t}).json()
    assert send("one")["delivery_status"] == "queued"
    assert send("two")["delivery_status"] == "queued"
    blocked = send("three")
    assert blocked["delivery_status"] == "failed" and "limit reached" in blocked["error"]
    assert len(phone.sent) == 2                                        # the third never reached the phone
    assert limited.get("/api/health").json()["sms_used_24h"] == 2


def test_long_message_counts_every_part(limited, phone):
    # one 3-part Kannada message cannot fit under a limit of 2
    msg = limited.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "ಪ" * 135}).json()
    assert msg["delivery_status"] == "failed" and msg["segments"] == 3
    assert phone.sent == []


def test_virtual_messages_never_use_up_the_quota(limited, phone):
    for _ in range(5):
        limited.post("/api/sms/send", json={"to": "+910000000001", "text": "simulated household"})
    assert limited.get("/api/health").json()["sms_used_24h"] == 0 and phone.sent == []


def test_a_blocked_send_does_not_count_against_the_limit(limited):
    for t in ("a", "b", "c", "d"):
        limited.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": t})
    assert limited.get("/api/health").json()["sms_used_24h"] == 2      # c and d were blocked, not sent


def test_local_config_allows_comments_and_placeholders(tmp_path):
    cfg = tmp_path / "local.json"
    cfg.write_text(
        '// a comment line\n{\n  // another one\n  "sms_daily_limit": 55,\n'
        '  "real_phones": {"H-014": "+91XXXXXXXXXX"}\n}\n', encoding="utf-8")
    s = load_settings(cfg)
    assert s.sms_daily_limit == 55
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db", real_phones=s.real_phones))) as c:
        lak = next(h for h in c.get("/api/households").json() if h["id"] == "H-014")
        assert lak["is_simulated"] == 1                                # a placeholder never becomes a real number
