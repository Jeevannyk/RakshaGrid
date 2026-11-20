"""A volunteer's SMS reply must do exactly what the page button does, and the hub must show what the gateway sent it.
Everything here uses the fake gateway phone or the simulator: nothing real is sent."""
import hmac
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.parser.parser import CANT, DONE, UNKNOWN, parse_reply
from conftest import REAL_RESIDENT, REAL_VOLUNTEER


def activity(client, limit=25):
    return client.get("/api/gateway/activity", params={"limit": limit}).json()


def sms(client, text, sender, env_id):
    return client.post("/webhook/gateway", json={"id": env_id, "event": "sms:received", "payload": {"message": text, "phoneNumber": sender}})


# ---------------------------------------------------------------- SMS and the page do the same thing
def outcome_of(tmp_path, name, via, text):
    """Dispatch Lakshmi to the nearest volunteer, reply by SMS or by the page, and return what changed."""
    with TestClient(create_app(Settings(db_path=tmp_path / f"{name}.db"))) as c:
        c.post("/api/dispatch", json={"household_id": "H-014"})                 # the nearest volunteer is V-02
        vol = next(v for v in c.get("/api/volunteers").json() if v["id"] == "V-02")
        if via == "sms":
            r = sms(c, text, vol["phone"], f"{name}-env")
            assert r.status_code == 200
        else:
            r = c.post(f"/api/volunteer/{vol['token']}/reply", json={"text": text})
            assert r.status_code == 200
        task = c.get("/api/tasks").json()[0]
        row = {q["id"]: q for q in c.get("/api/queue").json()["queue"]}.get("H-014")
        tok = next(h["token"] for h in c.get("/api/households").json() if h["id"] == "H-014")
        buddy = [a["kind"] for a in c.get(f"/api/buddy/{tok}").json()["alerts"]]
        again = next(c_ for c_ in c.get("/api/dispatch/candidates", params={"household_id": "H-014"}).json() if c_["id"] == "V-02")
        return {"task": task["status"], "household": row["status"] if row else "LEFT_THE_QUEUE", "buddy": buddy,
                "v02_free": not again["busy"], "v02_declined": again["declined"]}


@pytest.mark.parametrize("text, expected_task, expected_household", [
    ("DONE", "done", "LEFT_THE_QUEUE"),
    ("CANT", "cant", "ESCALATED"),
    ("Done.", "done", "LEFT_THE_QUEUE"),
    ("can't go", "cant", "ESCALATED"),
])
def test_a_volunteers_sms_reply_changes_exactly_what_the_page_button_changes(tmp_path, text, expected_task, expected_household):
    by_sms = outcome_of(tmp_path, "sms", "sms", text)
    by_page = outcome_of(tmp_path, "page", "page", text)
    assert by_sms == by_page                                                    # identical, field for field
    assert by_sms["task"] == expected_task and by_sms["household"] == expected_household


def test_the_real_volunteers_sms_closes_the_task_through_the_gateway_route(client, phone):
    client.post("/api/dispatch", json={"household_id": "H-014"})
    r = sms(client, "done", REAL_VOLUNTEER, "v1")
    assert r.json()["result"] == "received"
    assert client.get("/api/tasks").json()[0]["status"] == "done"


# ---------------------------------------------------------------- the hub shows what the gateway sent it
def test_a_resident_reply_appears_in_the_activity_with_who_it_was_and_what_it_meant(client):
    sms(client, "2", REAL_RESIDENT, "r1")
    row = activity(client)[0]
    assert row["event"] == "sms:received" and row["text"] == "2" and REAL_RESIDENT in row["sender"]
    assert row["outcome"] == "read as HELP, from resident H-014"


def test_a_volunteer_reply_appears_as_a_volunteer_reply(client):
    client.post("/api/dispatch", json={"household_id": "H-014"})
    sms(client, "DONE", REAL_VOLUNTEER, "v2")
    assert activity(client)[0]["outcome"] == "read as DONE, from volunteer V-02"


def test_a_reply_from_a_number_the_hub_does_not_know_is_shown_as_unknown(client):
    sms(client, "DONE", "+919000099999", "u1")                                  # for example a second SIM with another number
    row = activity(client)[0]
    assert "from an unknown number" in row["outcome"]
    assert "Looks like a volunteer's DONE/CANT" in row["outcome"]               # and it says why this matters
    last = client.get("/api/messages").json()[-1]
    assert last["role"] == "unknown" and last["channel"] == "sms"               # and it is kept in the message log too


def test_delivery_reports_and_repeats_are_logged(client):
    client.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "x"})
    client.post("/webhook/gateway", json={"id": "d1", "event": "sms:delivered", "payload": {"messageId": "gw-1"}})
    assert activity(client)[0]["outcome"] == "delivered report"
    client.post("/webhook/gateway", json={"id": "d1", "event": "sms:delivered", "payload": {"messageId": "gw-1"}})
    assert activity(client)[0]["outcome"].startswith("duplicate")


def test_a_rejected_webhook_is_logged_too(client):
    assert client.post("/webhook/gateway", content=b"not json").status_code == 400
    assert activity(client)[0]["outcome"] == "rejected: not JSON"


def test_a_wrong_signing_key_is_logged_and_refused(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db", gateway_signing_key="secret"))) as c:
        body = json.dumps({"id": "s1", "event": "sms:received", "payload": {"message": "1", "phoneNumber": "+910000000001"}}).encode()
        assert c.post("/webhook/gateway", content=body, headers={"X-Signature": "wrong", "X-Timestamp": "1"}).status_code == 401
        assert activity(c)[0]["outcome"] == "rejected: wrong signing key"
        good = hmac.new(b"secret", body + b"1", hashlib.sha256).hexdigest()
        assert c.post("/webhook/gateway", content=body, headers={"X-Signature": good, "X-Timestamp": "1"}).status_code == 200


def test_the_activity_is_newest_first_and_does_not_grow_forever(client):
    for i in range(205):
        sms(client, "1", REAL_RESIDENT, f"bulk{i}")
    rows = activity(client, 100)
    assert rows[0]["id"] > rows[-1]["id"] and len(rows) == 100
    assert len(activity(client, 100)) <= 100
    import sqlite3
    conn = sqlite3.connect(client.app.state.settings.db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM gateway_log").fetchone()[0] <= 201
    finally:
        conn.close()


# ---------------------------------------------------------------- an old registration is cleaned up
def test_registering_removes_an_old_registration_on_the_hubs_own_address_and_nothing_else(client, phone):
    phone.webhooks = [
        {"id": "old1", "event": "sms:received", "url": "http://127.0.0.1:9876/webhook"},          # left over from an earlier test
        {"id": "keep", "event": "sms:received", "url": "https://example.org/hook"},               # someone else's: never touched
    ]
    result = client.post("/api/gateway/register-webhook").json()["result"]
    assert any("removed an old registration" in line and "/webhook " not in line for line in result)
    urls = {w["url"] for w in phone.webhooks}
    assert "http://127.0.0.1:9876/webhook" not in urls and "https://example.org/hook" in urls
    assert sum(1 for w in phone.webhooks if w["url"].endswith("/webhook/gateway")) == 4


def test_registering_twice_changes_nothing_the_second_time(client, phone):
    client.post("/api/gateway/register-webhook")
    second = client.post("/api/gateway/register-webhook").json()["result"]
    assert second == [f"{e}: already registered" for e in ("sms:received", "sms:sent", "sms:delivered", "sms:failed")]
    assert len(phone.webhooks) == 4


# ---------------------------------------------------------------- the words a volunteer might use
@pytest.mark.parametrize("text", ["DONE", "done", "Done.", "done!", "DONE \U0001F44D", "visited", "completed, all fine", "ok done", "finished"])
def test_ways_to_say_done(text):
    assert parse_reply(text, "volunteer").type == DONE


@pytest.mark.parametrize("text", ["CANT", "can't", "can't go", "cannot", "can not", "couldn't", "unable to reach", "busy"])
def test_ways_to_say_cant(text):
    assert parse_reply(text, "volunteer").type == CANT


@pytest.mark.parametrize("text", ["not done", "no problem", "ok but cant", "1", "", "on my way", "HELP"])   # a plain "ok" now means ACCEPT
def test_things_that_must_not_count(text):
    assert parse_reply(text, "volunteer").type == UNKNOWN                       # "not done" is never read as DONE
