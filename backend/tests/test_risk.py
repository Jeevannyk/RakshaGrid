"""The risk engine and the ward alert. Simulator mode, or the fake gateway phone: nothing real is sent."""
import httpx
import pytest
from fastapi.testclient import TestClient

from app import selfcheck
from app.config import Settings
from app.main import create_app
from app.sms import service
from app.sms.gateway import GatewayBackend
from conftest import REAL_RESIDENT


@pytest.fixture(autouse=True)
def _fresh_self_check():
    selfcheck.reset()


@pytest.fixture
def hub(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        c.post("/api/sim/reset")
        yield c


def ward(hub, ward_id="W7") -> dict:
    return next(w for w in hub.get("/api/queue").json()["wards"] if w["id"] == ward_id)


def advance(hub, hours):
    hub.post("/api/sim/clock", json={"advance_hours": hours})


def reading(hub, level=None, rain=None, ward_id="W7"):
    body = {"ward_id": ward_id, **({"river_level_m": level} if level is not None else {}), **({"rain_mm_h": rain} if rain is not None else {})}
    r = hub.post("/api/readings", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- the rules
def test_a_ward_with_no_readings_is_normal(hub):
    w = ward(hub)
    assert w["risk_state"] == "NORMAL" and w["risk"]["eta_hours"] is None and w["risk"]["heuristic"] is True


def test_a_rising_river_goes_normal_then_watch_then_critical_with_an_eta(hub):
    assert reading(hub, 5.2)["state"] == "NORMAL"                    # one reading: no rate yet
    advance(hub, 1)
    r = reading(hub, 5.8)                                           # 0.6 m/h: about 4.5 h to the 8.5 m flood mark
    assert r["state"] == "WATCH" and 4.3 <= r["eta_hours"] <= 4.7
    advance(hub, 1)
    assert reading(hub, 6.5)["state"] == "WATCH"                    # about 3.1 h: just outside the Critical line
    advance(hub, 1)
    r = reading(hub, 7.2)                                           # about 2 h
    assert r["state"] == "CRITICAL" and r["eta_hours"] <= 3
    assert any("past flood level" in why for why in r["reasons"])
    assert ward(hub)["risk_state"] == "CRITICAL"                    # the ward itself moved, so the ranking uses it


def test_heavy_rain_alone_is_a_watch(hub):
    assert reading(hub, rain=25)["state"] == "WATCH"
    assert reading(hub, rain=5)["state"] == "NORMAL"                # the latest rain reading wins


def test_a_river_near_the_past_flood_level_is_critical_without_any_rate(hub):
    r = reading(hub, 7.7)                                           # over 90% of 8.5 m
    assert r["state"] == "CRITICAL" and r["eta_hours"] is None


def test_three_homes_reporting_water_make_a_ward_critical(hub):
    for hid in ("H-002", "H-003"):
        hub.post("/api/sim/reply", json={"household_id": hid, "text": "3"})
    assert ward(hub)["risk_state"] == "NORMAL"                      # two reports are not enough
    hub.post("/api/sim/reply", json={"household_id": "H-004", "text": "3 2"})
    w = ward(hub)
    assert w["risk_state"] == "CRITICAL" and w["risk"]["water_reports"] == 3
    assert any("3 homes report water" in why for why in w["risk"]["reasons"])


def test_the_same_home_reporting_twice_counts_once(hub):
    for _ in range(4):
        hub.post("/api/sim/reply", json={"household_id": "H-002", "text": "3"})
    assert ward(hub)["risk"]["water_reports"] == 1 and ward(hub)["risk_state"] == "NORMAL"


def test_a_level_that_is_far_below_the_flood_mark_is_calm(hub):
    reading(hub, 3.0)
    advance(hub, 2)
    assert reading(hub, 3.1)["state"] == "NORMAL"                   # rising, but nowhere near


def test_a_falling_river_has_no_eta(hub):
    reading(hub, 6.0)
    advance(hub, 1)
    r = reading(hub, 5.5)
    assert r["eta_hours"] is None and r["state"] == "NORMAL"


def test_readings_are_validated(hub):
    assert hub.post("/api/readings", json={"ward_id": "W7"}).status_code == 400
    assert hub.post("/api/readings", json={"ward_id": "W99", "rain_mm_h": 5}).status_code == 404
    assert hub.post("/api/readings", json={"ward_id": "W7", "rain_mm_h": -1}).status_code == 422


# ---------------------------------------------------------------- a person's decision beats the engine
def test_a_state_set_by_a_person_is_left_alone_until_returned_to_automatic(hub):
    hub.post("/api/wards/W7/state", json={"state": "CRITICAL"})
    assert ward(hub)["manual"] is True
    reading(hub, 3.0, rain=1)                                        # calm readings arrive
    assert ward(hub)["risk_state"] == "CRITICAL"                     # the engine does not override a person
    r = hub.post("/api/wards/W7/auto").json()
    assert r["state"] == "NORMAL" and r["manual"] is False
    assert hub.post("/api/wards/W7/state", json={"state": "PANIC"}).status_code == 400


def test_the_simulator_buttons_also_count_as_a_persons_decision(hub):
    hub.post("/api/sim/ward-state", json={"ward_id": "W7", "state": "CRITICAL"})
    reading(hub, 3.0)
    assert ward(hub)["risk_state"] == "CRITICAL" and ward(hub)["manual"] is True


# ---------------------------------------------------------------- the confirmed alert
def make_critical(hub, ward_id="W7"):
    hub.post(f"/api/wards/{ward_id}/state", json={"state": "CRITICAL"})


def test_only_a_critical_ward_can_be_alerted(hub):
    r = hub.post("/api/wards/W7/alert")
    assert r.status_code == 409 and "Only a Critical ward" in r.json()["detail"]
    hub.post("/api/wards/W7/state", json={"state": "WATCH"})
    assert hub.post("/api/wards/W7/alert").status_code == 409
    assert hub.get("/api/wards/W7/alert-preview").json()["can_alert"] is False


def test_alert_goes_to_every_home_in_the_ward_as_a_virtual_message(hub):
    make_critical(hub)
    pre = hub.get("/api/wards/W7/alert-preview").json()
    assert pre["can_alert"] and pre["households"] == 14 and pre["sms_parts"] == 0 and pre["real_phones"] == []
    r = hub.post("/api/wards/W7/alert").json()
    assert r["households"] == 14 and r["delivered"] == 14 and r["failed"] == 0 and r["real_sent"] == 0
    assert r["text"].startswith("FLOOD ALERT Ward 7.") and len(r["text"]) <= 160 and r["text"].isascii()
    sent = [m for m in hub.get("/api/messages").json() if m["purpose"] == "alert"]
    assert len(sent) == 14 and {m["channel"] for m in sent} == {"sim"}
    assert hub.get("/api/health").json()["sms_used_24h"] == 0
    homes = {q["id"]: q for q in hub.get("/api/queue").json()["queue"]}
    assert homes["H-014"]["status"] == "ALERTED" and homes["H-014"]["alerted"] and homes["H-014"]["delivered"]
    assert homes["H-020"]["status"] == "UNALERTED"                   # another ward is not touched


def test_the_alert_cannot_be_sent_twice_for_one_critical_period(hub):
    make_critical(hub)
    assert hub.post("/api/wards/W7/alert").status_code == 200
    again = hub.post("/api/wards/W7/alert")
    assert again.status_code == 409 and "already sent" in again.json()["detail"]
    assert hub.get("/api/wards/W7/alert-preview").json()["already_alerted"] is True


def test_leaving_critical_means_the_next_critical_needs_a_new_confirmation(hub):
    make_critical(hub)
    hub.post("/api/wards/W7/alert")
    assert ward(hub)["alerted_at"]
    hub.post("/api/wards/W7/state", json={"state": "NORMAL"})
    assert ward(hub)["alerted_at"] is None
    make_critical(hub)
    assert hub.post("/api/wards/W7/alert").status_code == 200


def test_a_household_with_a_volunteer_on_the_way_is_not_alerted_again(hub):
    make_critical(hub)
    hub.post("/api/dispatch", json={"household_id": "H-014"})
    r = hub.post("/api/wards/W7/alert").json()
    assert r["households"] == 13
    assert {q["id"]: q for q in hub.get("/api/queue").json()["queue"]}["H-014"]["status"] == "DISPATCHED"


# ---------------------------------------------------------------- with the (fake) gateway phone: real SMS only to real phones
@pytest.fixture
def live(tmp_path, phone, monkeypatch):
    settings = Settings(db_path=tmp_path / "t.db", sms_backend="gateway", sms_daily_limit=50, real_phones={"H-014": REAL_RESIDENT})
    monkeypatch.setattr(service, "make_gateway",
                        lambda s: GatewayBackend(s.gateway_url, "u", "p", transport=httpx.MockTransport(phone.handler)))
    with TestClient(create_app(settings)) as c:
        yield c


def test_the_preview_says_exactly_how_many_real_sms_the_alert_will_use(live, phone):
    make_critical(live)
    pre = live.get("/api/wards/W7/alert-preview").json()
    assert pre["sms_parts"] == 1 and [h["id"] for h in pre["real_phones"]] == ["H-014"] and pre["over_limit"] is False
    assert phone.sent == []                                           # previewing sends nothing


def test_only_the_real_phone_gets_a_real_sms_and_its_silence_clock_waits_for_the_receipt(live, phone):
    make_critical(live)
    r = live.post("/api/wards/W7/alert").json()
    assert r["real_sent"] == 1 and r["delivered"] == 13 and r["waiting_for_receipt"] == 1
    assert len(phone.sent) == 1 and REAL_RESIDENT in phone.sent[0] and "FLOOD ALERT Ward 7." in phone.sent[0]
    row = {q["id"]: q for q in live.get("/api/queue").json()["queue"]}["H-014"]
    assert row["alerted"] is True and row["delivered"] is False       # sent, but not delivered yet
    live.post("/webhook/gateway", json={"id": "e1", "event": "sms:delivered", "payload": {"messageId": "gw-1"}})
    row = {q["id"]: q for q in live.get("/api/queue").json()["queue"]}["H-014"]
    assert row["delivered"] is True                                   # the receipt started the clock


def test_the_daily_cap_stops_the_real_alert_but_not_the_virtual_ones(tmp_path, phone, monkeypatch):
    settings = Settings(db_path=tmp_path / "t.db", sms_backend="gateway", sms_daily_limit=0, real_phones={"H-014": REAL_RESIDENT})
    monkeypatch.setattr(service, "make_gateway",
                        lambda s: GatewayBackend(s.gateway_url, "u", "p", transport=httpx.MockTransport(phone.handler)))
    with TestClient(create_app(settings)) as c:
        make_critical(c)
        assert c.get("/api/wards/W7/alert-preview").json()["over_limit"] is True
        r = c.post("/api/wards/W7/alert").json()
        assert r["failed"] == 1 and "limit reached" in r["first_error"] and r["delivered"] == 13 and phone.sent == []
