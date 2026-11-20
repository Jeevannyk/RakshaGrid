"""Send-saved-message-to-all-real-phones. Uses the fake gateway phone only; nothing real is sent."""
import json

from conftest import REAL_RESIDENT, REAL_VOLUNTEER


def test_saved_message_goes_to_every_real_phone_and_only_those(client, phone):
    sent = client.post("/api/sms/send-real").json()
    assert {m["household_id"] or m["volunteer_id"] for m in sent} == {"H-014", "V-02"}
    assert all(m["channel"] == "sms" for m in sent)
    assert len(phone.sent) == 2                      # 35 simulated households and 4 volunteers got nothing
    both = phone.sent[0] + phone.sent[1]
    assert REAL_RESIDENT in both and REAL_VOLUNTEER in both


def test_same_saved_text_every_click(client, phone):
    first = client.post("/api/sms/send-real").json()
    second = client.post("/api/sms/send-real").json()
    texts = {m["body"] for m in first + second}
    assert len(texts) == 1                           # always the configured message, never anything else
    assert len(phone.sent) == 4


def test_page_can_preview_before_sending(client, phone):
    info = client.get("/api/real-recipients").json()
    assert {r["id"] for r in info["recipients"]} == {"H-014", "V-02"}
    assert info["message"] and info["sms_parts_needed"] == 2
    assert phone.sent == []                          # previewing sends nothing


def test_single_send_still_works(client, phone):
    msg = client.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "just one"}).json()
    assert msg["body"] == "just one" and len(phone.sent) == 1


def test_no_real_phones_configured_is_a_clear_error(tmp_path):
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        r = c.post("/api/sms/send-real")
        assert r.status_code == 400 and "real_phones" in r.json()["detail"]
