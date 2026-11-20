"""Dispatch, tasks, the volunteer and buddy pages. Simulator mode, or the fake gateway phone: nothing real is sent."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from conftest import REAL_VOLUNTEER


@pytest.fixture
def hub(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        yield c


def queue(hub) -> dict:
    return {q["id"]: q for q in hub.get("/api/queue").json()["queue"]}


def prepare(hub):
    hub.post("/api/sim/reset")
    hub.post("/api/sim/ward-state", json={"ward_id": "W7", "state": "CRITICAL"})
    hub.post("/api/sim/alert", json={"ward_id": "W7"})


def token_of(hub, kind, ident) -> str:
    rows = hub.get("/api/households" if kind == "household" else "/api/volunteers").json()
    return next(r["token"] for r in rows if r["id"] == ident)


def dispatch(hub, household="H-014", volunteer=None):
    body = {"household_id": household, **({"volunteer_id": volunteer} if volunteer else {})}
    return hub.post("/api/dispatch", json=body)


def tasks(hub):
    return hub.get("/api/tasks").json()


# ---------------------------------------------------------------- choosing who to send
def test_candidates_nearest_first_with_distance(hub):
    c = hub.get("/api/dispatch/candidates", params={"household_id": "H-014"}).json()
    assert len(c) == 5
    assert c[0]["id"] == "V-02" and 0.4 < c[0]["distance_km"] < 0.55
    assert [x["distance_km"] for x in c] == sorted(x["distance_km"] for x in c)
    assert all(x["eligible"] for x in c)


def test_dispatch_picks_the_nearest_free_volunteer(hub):
    prepare(hub)
    r = dispatch(hub)
    assert r.status_code == 200
    body = r.json()
    assert body["volunteer"]["id"] == "V-02" and body["notified"] is True
    assert queue(hub)["H-014"]["status"] == "DISPATCHED"


def test_dispatched_household_drops_below_everyone_still_waiting(hub):
    prepare(hub)
    dispatch(hub)
    row = queue(hub)["H-014"]
    assert row["rank"] == 36 and row["reason"].startswith("volunteer sent")


def test_one_open_task_per_volunteer_and_per_household(hub):
    prepare(hub)
    dispatch(hub)
    again = dispatch(hub)                                            # same household
    assert again.status_code == 409
    busy = dispatch(hub, "H-005", "V-02")                            # same volunteer, another household
    assert busy.status_code == 409 and "already has an open task" in busy.json()["detail"]
    other = dispatch(hub, "H-005")                                   # nearest FREE volunteer instead
    assert other.status_code == 200 and other.json()["volunteer"]["id"] != "V-02"


def test_unknown_household_or_volunteer(hub):
    assert dispatch(hub, "H-999").status_code == 404
    assert dispatch(hub, "H-014", "V-99").status_code == 404


# ---------------------------------------------------------------- the task SMS
def test_task_sms_is_short_plain_and_actionable(hub):
    prepare(hub)
    dispatch(hub)
    sms = [m for m in hub.get("/api/messages").json() if m["role"] == "volunteer" and m["direction"] == "out"][-1]
    assert sms["body"].startswith("TASK 1: Visit Lakshmi Amma, 82")
    assert "Door 3-45" in sms["body"] and "Ganesh temple" in sms["body"] and "Reply DONE or CANT" in sms["body"]
    assert len(sms["body"]) <= 160 and sms["body"].isascii() and sms["segments"] == 1
    assert sms["volunteer_id"] == "V-02" and sms["household_id"] == "H-014"


def test_simulator_mode_sends_no_real_sms(hub):
    prepare(hub)
    dispatch(hub)
    assert {m["channel"] for m in hub.get("/api/messages").json()} == {"sim"}
    assert hub.get("/api/health").json()["sms_used_24h"] == 0


# ---------------------------------------------------------------- DONE, CANT, timeout
def test_volunteer_done_closes_the_task_and_the_household(hub):
    prepare(hub)
    dispatch(hub)
    reply = hub.post("/api/sim/volunteer-reply", json={"volunteer_id": "V-02", "text": "DONE"}).json()
    assert reply["parsed_type"] == "DONE" and reply["role"] == "volunteer"
    t = tasks(hub)[0]
    assert t["status"] == "done" and t["closed_ts"]
    assert "H-014" not in queue(hub) and len(queue(hub)) == 35        # off the list, the queue reordered
    cands = hub.get("/api/dispatch/candidates", params={"household_id": "H-005"}).json()
    assert next(c for c in cands if c["id"] == "V-02")["eligible"]    # free again


def test_volunteer_cant_sends_it_back_and_sends_no_sms(hub):
    prepare(hub)
    dispatch(hub)
    before = len(hub.get("/api/messages").json())
    hub.post("/api/sim/volunteer-reply", json={"volunteer_id": "V-02", "text": "CANT"})
    msgs = hub.get("/api/messages").json()
    assert len(msgs) == before + 1 and msgs[-1]["direction"] == "in"  # only the volunteer's own reply, nothing sent out
    assert tasks(hub)[0]["status"] == "cant"
    assert queue(hub)["H-014"]["status"] == "ESCALATED"
    cands = hub.get("/api/dispatch/candidates", params={"household_id": "H-014"}).json()
    assert next(c for c in cands if c["id"] == "V-02")["declined"]
    second = dispatch(hub)                                            # the coordinator picks again
    assert second.json()["volunteer"]["id"] in ("V-04", "V-05")


def test_done_with_no_open_task_is_harmless(hub):
    prepare(hub)
    r = hub.post("/api/sim/volunteer-reply", json={"volunteer_id": "V-03", "text": "DONE"})
    assert r.status_code == 200 and tasks(hub) == []


def test_a_task_with_no_answer_is_flagged_and_can_be_reassigned(hub):
    prepare(hub)
    dispatch(hub)
    assert tasks(hub)[0]["overdue"] is False
    hub.post("/api/sim/clock", json={"advance_hours": 1})
    assert tasks(hub)[0]["overdue"] is True                           # nothing happened by itself, it is only flagged
    assert len(tasks(hub)) == 1
    r = hub.post("/api/tasks/1/reassign", json={})
    assert r.status_code == 200 and r.json()["volunteer"]["id"] != "V-02"
    ts = {t["id"]: t for t in tasks(hub)}
    assert ts[1]["status"] == "timeout" and ts[2]["status"] == "open"


def test_reassign_refuses_when_nobody_else_is_free(hub):
    prepare(hub)
    dispatch(hub)
    for ident, vol in (("H-001", "V-01"), ("H-002", "V-03"), ("H-003", "V-04"), ("H-004", "V-05")):
        assert dispatch(hub, ident, vol).status_code == 200            # everyone else is busy now
    r = hub.post("/api/tasks/1/reassign", json={})
    assert r.status_code == 409 and tasks(hub)[-1]["status"] == "open"


def test_coordinator_can_record_done_and_mark_safe(hub):
    prepare(hub)
    dispatch(hub)
    assert hub.post("/api/tasks/1/done").status_code == 200
    assert hub.post("/api/tasks/1/done").status_code == 409           # already closed
    dispatch(hub, "H-005")
    safe = hub.post("/api/households/H-005/mark-safe").json()
    assert safe["status"] == "CLOSED" and "H-005" not in queue(hub)
    assert [t["status"] for t in tasks(hub)] == ["cancelled", "done"]


# ---------------------------------------------------------------- the buddy and the volunteer pages
def test_buddy_is_told_when_help_is_asked_and_when_a_volunteer_is_sent(hub):
    prepare(hub)
    hub.post("/api/sim/reply", json={"household_id": "H-014", "text": "2"})
    tok = token_of(hub, "household", "H-014")
    first = hub.get(f"/api/buddy/{tok}").json()
    assert [a["kind"] for a in first["alerts"]] == ["HELP"] and first["volunteer_on_the_way"] is False
    dispatch(hub)
    later = hub.get(f"/api/buddy/{tok}").json()
    assert [a["kind"] for a in later["alerts"]] == ["DISPATCHED", "HELP"] and later["volunteer_on_the_way"] is True
    assert "Rohan" in later["alerts"][0]["text"]


def test_no_sms_is_ever_sent_to_a_buddy(hub):
    prepare(hub)
    hub.post("/api/sim/reply", json={"household_id": "H-014", "text": "2"})
    dispatch(hub)
    assert not [m for m in hub.get("/api/messages").json() if m["role"] == "buddy" and m["direction"] == "out"]


def test_buddy_can_answer_from_their_page(hub):
    prepare(hub)
    tok = token_of(hub, "household", "H-005")
    r = hub.post(f"/api/buddy/{tok}/reply", json={"text": "need volunteer"}).json()
    assert r["role"] == "buddy" and r["channel"] == "page" and r["parsed_type"] == "NEED_VOLUNTEER"
    assert "buddy: needs volunteer" in queue(hub)["H-005"]["reason"]


def test_pages_are_served_and_bad_links_are_404(hub):
    assert hub.get(f"/b/{token_of(hub, 'household', 'H-005')}").status_code == 200
    assert hub.get(f"/v/{token_of(hub, 'volunteer', 'V-02')}").status_code == 200
    assert hub.get("/api/buddy/nope").status_code == 404
    assert hub.get("/api/volunteer/nope").status_code == 404
    assert hub.post("/api/volunteer/nope/reply", json={"text": "DONE"}).status_code == 404


def test_volunteer_page_shows_the_task_and_done_closes_it(hub):
    prepare(hub)
    tok = token_of(hub, "volunteer", "V-02")
    assert hub.get(f"/api/volunteer/{tok}").json()["task"] is None
    dispatch(hub)
    task = hub.get(f"/api/volunteer/{tok}").json()["task"]
    assert task["name"] == "Lakshmi Amma" and task["address"] == "Door 3-45, Temple Road" and task["distance_km"] < 1
    r = hub.post(f"/api/volunteer/{tok}/reply", json={"text": "DONE"}).json()
    assert r["channel"] == "page" and r["parsed_type"] == "DONE"
    state = hub.get(f"/api/volunteer/{tok}").json()
    assert state["task"] is None and state["history"][0]["status"] == "done"
    assert "H-014" not in queue(hub)


def test_reset_clears_tasks_and_buddy_alerts(hub):
    prepare(hub)
    hub.post("/api/sim/reply", json={"household_id": "H-014", "text": "2"})
    dispatch(hub)
    hub.post("/api/sim/reset")
    assert tasks(hub) == []
    assert hub.get(f"/api/buddy/{token_of(hub, 'household', 'H-014')}").json()["alerts"] == []


def test_old_database_without_the_task_columns_is_upgraded(tmp_path):
    db = tmp_path / "old.db"
    old = sqlite3.connect(db)
    old.executescript("""
        CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, household_id TEXT NOT NULL, volunteer_id TEXT,
            created_ts TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', reason_text TEXT, closed_ts TEXT);
    """)
    old.commit()
    old.close()
    with TestClient(create_app(Settings(db_path=db))) as c:
        assert c.get("/api/tasks").json() == []
        assert c.post("/api/dispatch", json={"household_id": "H-014"}).status_code == 200


# ---------------------------------------------------------------- with the (fake) gateway phone
def test_dispatch_sends_exactly_one_sms_to_the_real_volunteer(client, phone):
    r = client.post("/api/dispatch", json={"household_id": "H-014"}).json()
    assert r["volunteer"]["id"] == "V-02" and r["notified"] is True
    assert len(phone.sent) == 1 and REAL_VOLUNTEER in phone.sent[0] and "TASK 1" in phone.sent[0]


def test_cant_and_done_send_nothing_back(client, phone):
    client.post("/api/dispatch", json={"household_id": "H-014"})
    sent = len(phone.sent)
    client.post("/webhook/gateway", json={"id": "c1", "event": "sms:received",
                                          "payload": {"message": "CANT", "sender": REAL_VOLUNTEER}})
    assert client.get("/api/tasks").json()[0]["status"] == "cant" and len(phone.sent) == sent


def test_real_volunteer_done_by_sms_closes_the_task(client, phone):
    client.post("/api/dispatch", json={"household_id": "H-014"})
    client.post("/webhook/gateway", json={"id": "d1", "event": "sms:received",
                                          "payload": {"message": "done", "sender": REAL_VOLUNTEER}})
    assert client.get("/api/tasks").json()[0]["status"] == "done"
    assert not [q for q in client.get("/api/queue").json()["queue"] if q["id"] == "H-014"]


def test_failed_sms_keeps_the_task_and_can_be_resent(client, phone):
    phone.fail = True
    r = client.post("/api/dispatch", json={"household_id": "H-014"}).json()
    assert r["notified"] is False and "503" in r["notice"]["error"]
    t = client.get("/api/tasks").json()[0]
    assert t["status"] == "open" and t["notice"]["delivery_status"] == "failed"
    phone.fail = False
    again = client.post(f"/api/tasks/{t['id']}/resend").json()
    assert again["notified"] is True and len(phone.sent) == 1


def test_the_daily_cap_still_applies_to_dispatch(tmp_path, phone, monkeypatch):
    import httpx
    from app.sms import service
    from app.sms.gateway import GatewayBackend
    settings = Settings(db_path=tmp_path / "t.db", sms_backend="gateway", sms_daily_limit=0,
                        real_phones={"V-02": REAL_VOLUNTEER})
    monkeypatch.setattr(service, "make_gateway",
                        lambda s: GatewayBackend(s.gateway_url, "u", "p", transport=httpx.MockTransport(phone.handler)))
    with TestClient(create_app(settings)) as c:
        r = c.post("/api/dispatch", json={"household_id": "H-014"}).json()
        assert r["notified"] is False and "limit reached" in r["notice"]["error"] and phone.sent == []
