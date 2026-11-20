"""Defects found by the full live QA pass. Each test fails without its fix. Practice mode only: nothing here can send a real SMS."""
import concurrent.futures as cf
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def hub(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        yield c


def queue_ok(hub):
    r = hub.get("/api/queue")
    assert r.status_code == 200, r.text[:200]
    return {q["id"]: q for q in r.json()["queue"]}


# ---------------------------------------------------------------- ranking weights: a bad value must never break the queue
@pytest.mark.parametrize("body", [
    {"risk": "banana"},                                   # a table replaced by text
    {"vulnerability": {"bedridden": "lots"}},             # a number replaced by text
    {"risk": {"CRITICAL": -5}},                           # negative: would rank a Critical ward last
    {"risk": {"CRITICAL": True}},                         # a boolean is not a number here
    {"risk": {"CRITICAL": 1e9}},                          # silly size
    {"silence": {"per_hour": None}},
    {"silence_timers": {"fast_flags": "bedridden"}},      # a list replaced by text
    {"silence_timers": {"fast_flags": [1, 2]}},
])
def test_a_bad_weight_is_refused_and_saves_nothing(hub, body):
    before = hub.get("/api/ranking/weights").json()
    r = hub.put("/api/ranking/weights", json=body)
    assert r.status_code == 422, (body, r.status_code)
    assert hub.get("/api/ranking/weights").json() == before
    queue_ok(hub)


def test_nan_and_infinity_are_refused(hub):
    for raw in ('{"risk": {"CRITICAL": NaN}}', '{"risk": {"CRITICAL": Infinity}}'):
        r = hub.put("/api/ranking/weights", content=raw, headers={"Content-Type": "application/json"})
        assert r.status_code == 422
    queue_ok(hub)


def test_a_non_object_body_is_refused(hub):
    assert hub.put("/api/ranking/weights", json=[1, 2]).status_code == 422


def test_good_overrides_still_work_and_unknown_keys_are_ignored(hub):
    assert hub.put("/api/ranking/weights", json={"risk": {"CRITICAL": 5}, "made_up": 1, "age": {"nope": 2}}).status_code == 200
    w = hub.get("/api/ranking/weights").json()
    assert w["risk"]["CRITICAL"] == 5 and "made_up" not in w and "nope" not in w["age"]
    assert hub.put("/api/ranking/weights", json={"risk": {"WATCH": 0}}).status_code == 200      # zero is allowed (switches a factor off)


def test_corrupt_weights_already_in_the_database_cannot_brick_the_hub(hub, tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.execute("INSERT OR REPLACE INTO config(key, value) VALUES('ranking_weights', ?)",
                 ('{"risk": "banana", "vulnerability": {"bedridden": "lots", "disabled": 4}, "silence": {"per_hour": null}}',))
    conn.commit()
    conn.close()
    q = queue_ok(hub)                                                    # a bad stored value falls back to the default
    assert len(q) == 36
    w = hub.get("/api/ranking/weights").json()
    assert w["risk"]["CRITICAL"] == 4 and w["vulnerability"]["bedridden"] == 5 and w["silence"]["per_hour"] == 0.5


def test_weights_stored_as_non_json_text_fall_back_to_defaults(hub, tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.execute("INSERT OR REPLACE INTO config(key, value) VALUES('ranking_weights', 'not json at all')")
    conn.commit()
    conn.close()
    assert len(queue_ok(hub)) == 36
    assert hub.put("/api/ranking/weights", json={"risk": {"CRITICAL": 5}}).status_code == 200    # and it can be repaired by saving


# ---------------------------------------------------------------- a double click must not create two tasks
def test_ten_simultaneous_dispatches_for_one_home_create_exactly_one_task(hub):
    hub.post("/api/sim/reset")
    hub.post("/api/wards/W7/state", json={"state": "CRITICAL"})
    with cf.ThreadPoolExecutor(10) as ex:
        codes = list(ex.map(lambda _: hub.post("/api/dispatch", json={"household_id": "H-006", "volunteer_id": "V-01"}).status_code, range(10)))
    assert codes.count(200) == 1 and set(codes) <= {200, 409}, codes
    tasks = [t for t in hub.get("/api/tasks").json() if t["household"]["id"] == "H-006"]
    assert len(tasks) == 1
    sms = [m for m in hub.get("/api/messages?limit=100").json() if m["role"] == "volunteer" and m["direction"] == "out"]
    assert len(sms) == 1                                                 # one task SMS, not ten


def test_one_volunteer_cannot_be_given_two_open_tasks_by_a_race(hub):
    hub.post("/api/sim/reset")
    hub.post("/api/wards/W7/state", json={"state": "CRITICAL"})
    homes = ["H-006", "H-001", "H-003", "H-008", "H-010", "H-014"]
    with cf.ThreadPoolExecutor(len(homes)) as ex:
        codes = list(ex.map(lambda h: hub.post("/api/dispatch", json={"household_id": h, "volunteer_id": "V-01"}).status_code, homes))
    assert codes.count(200) == 1, codes
    assert len([t for t in hub.get("/api/tasks").json() if t["status"] == "open" and t["volunteer"]["id"] == "V-01"]) == 1


def test_simultaneous_reassigns_of_one_task_hand_it_on_once(hub):
    hub.post("/api/sim/reset")
    hub.post("/api/wards/W7/state", json={"state": "CRITICAL"})
    t = hub.post("/api/dispatch", json={"household_id": "H-006"}).json()["task_id"]
    with cf.ThreadPoolExecutor(6) as ex:
        codes = list(ex.map(lambda _: hub.post(f"/api/tasks/{t}/reassign", json={}).status_code, range(6)))
    assert codes.count(200) == 1, codes
    assert len([x for x in hub.get("/api/tasks").json() if x["household"]["id"] == "H-006" and x["status"] == "open"]) == 1


# ---------------------------------------------------------------- the gateway webhook must never 500 on odd JSON
@pytest.mark.parametrize("raw", [
    "[]", '"x"', "5", "null", "true", "[1, 2]",
    '{"event": 5, "payload": null}',
    '{"event": "sms:received", "payload": [1]}',
    '{"event": "sms:received", "payload": "text"}',
    '{"event": "sms:delivered", "payload": {"messageId": 123}}',
    '{"event": "sms:failed", "payload": {"messageId": "g1", "reason": 42}}',
    '{"id": 7, "event": "sms:received", "payload": {"phoneNumber": 999, "message": 5}}',
    '{"event": ["sms:received"], "payload": {}}',
    "{}",
])
def test_the_webhook_survives_odd_shapes(hub, raw):
    r = hub.post("/webhook/gateway", content=raw, headers={"Content-Type": "application/json"})
    assert r.status_code in (200, 400), (raw, r.status_code, r.text[:100])
    assert hub.get("/api/health").status_code == 200


def test_a_non_object_webhook_body_is_logged_as_rejected(hub):
    assert hub.post("/webhook/gateway", content="[1]", headers={"Content-Type": "application/json"}).status_code == 400
    assert any("not a JSON object" in a["outcome"] for a in hub.get("/api/gateway/activity").json())


# ---------------------------------------------------------------- the risk endpoints must report the REAL ward state
def test_a_pinned_ward_reports_its_real_state_not_the_engines_suggestion(hub):
    hub.post("/api/sim/reset")
    hub.post("/api/wards/W7/state", json={"state": "WATCH"})                 # a person pins it
    r = hub.post("/api/readings", json={"ward_id": "W7", "river_level_m": 8.4}).json()
    assert r["state"] == "WATCH" and r["manual"] is True and r["suggested_state"] == "CRITICAL"
    g = hub.get("/api/wards/W7/risk").json()
    assert g["state"] == "WATCH" and g["manual"] is True and g["suggested_state"] == "CRITICAL"
    ward = next(w for w in hub.get("/api/queue").json()["wards"] if w["id"] == "W7")
    assert ward["risk_state"] == "WATCH"                                     # and the dashboard agreed all along


def test_an_unpinned_ward_reports_the_same_state_and_suggestion(hub):
    hub.post("/api/sim/reset")
    r = hub.post("/api/readings", json={"ward_id": "W7", "river_level_m": 8.4}).json()
    assert r["state"] == "CRITICAL" == r["suggested_state"] and r["manual"] is False


def test_the_risk_endpoint_is_current_without_waiting_for_a_dashboard_refresh(hub):
    hub.post("/api/sim/reset")
    homes = [h["id"] for h in hub.get("/api/households").json() if h["ward_id"] == "W18"][:3]
    for h in homes[:2]:
        hub.post("/api/sim/reply", json={"household_id": h, "text": "3"})
    assert hub.get("/api/wards/W18/risk").json()["state"] != "CRITICAL"
    hub.post("/api/sim/reply", json={"household_id": homes[2], "text": "3"})            # the third distinct home
    r = hub.get("/api/wards/W18/risk").json()                                          # no /api/queue call in between
    assert r["state"] == "CRITICAL" and r["manual"] is False and r["suggested_state"] == "CRITICAL"
