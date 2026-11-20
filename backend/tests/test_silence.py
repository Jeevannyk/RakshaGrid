"""Silence timers, the re-ping, the ward-unreachable rule and the hub self-check. No real SMS is possible here."""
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


def homes(hub) -> dict:
    return {q["id"]: q for q in hub.get("/api/queue").json()["queue"]}


def ward(hub, ward_id="W7") -> dict:
    return next(w for w in hub.get("/api/queue").json()["wards"] if w["id"] == ward_id)


def alert_ward(hub, ward_id="W7"):
    hub.post(f"/api/wards/{ward_id}/state", json={"state": "CRITICAL"})
    r = hub.post(f"/api/wards/{ward_id}/alert")
    assert r.status_code == 200, r.text


def advance(hub, hours):
    hub.post("/api/sim/clock", json={"advance_hours": hours})


# ---------------------------------------------------------------- silent homes
def test_nobody_is_silent_before_the_timer(hub):
    alert_ward(hub)
    advance(hub, 0.2)
    assert {h["status"] for h in homes(hub).values() if h["ward_id"] == "W7"} == {"ALERTED"}


def test_fragile_households_go_silent_first(hub):
    alert_ward(hub)
    advance(hub, 0.6)                                                # 36 minutes: past 30 (half of 60), short of 60
    h = homes(hub)
    assert h["H-014"]["status"] == "SILENT"                          # bedridden: half the time
    assert h["H-001"]["status"] == "SILENT"                          # disabled: half the time
    assert h["H-002"]["status"] == "ALERTED"                         # elderly alone: the normal 60 minutes
    advance(hub, 0.6)                                                # 72 minutes in
    assert homes(hub)["H-002"]["status"] == "SILENT"


def test_a_reply_means_never_silent(hub):
    alert_ward(hub)
    hub.post("/api/sim/reply", json={"household_id": "H-002", "text": "1"})
    hub.post("/api/sim/reply", json={"household_id": "H-005", "text": "2"})
    advance(hub, 2)
    h = homes(hub)
    assert h["H-002"]["status"] == "REPLIED_SAFE" and h["H-005"]["status"] == "REPLIED_HELP"


def test_a_silent_home_that_then_replies_comes_back(hub):
    alert_ward(hub)
    advance(hub, 2)
    assert homes(hub)["H-005"]["status"] == "SILENT"
    hub.post("/api/sim/reply", json={"household_id": "H-005", "text": "2"})
    assert homes(hub)["H-005"]["status"] == "REPLIED_HELP"


def test_a_silent_home_with_a_buddy_tells_the_buddy_once_and_sends_no_sms(hub):
    alert_ward(hub)
    advance(hub, 0.6)
    homes(hub)
    homes(hub)                                                       # more heartbeats must not repeat the alert
    tok = next(h["token"] for h in hub.get("/api/households").json() if h["id"] == "H-014")
    alerts = hub.get(f"/api/buddy/{tok}").json()["alerts"]
    assert [a["kind"] for a in alerts] == ["SILENT"] and "has not replied" in alerts[0]["text"]
    assert not [m for m in hub.get("/api/messages").json() if m["role"] == "buddy" and m["direction"] == "out"]


def test_the_hub_never_sends_by_itself_however_long_it_waits(hub):
    alert_ward(hub)
    before = len(hub.get("/api/messages").json())
    advance(hub, 5)
    homes(hub)
    assert len(hub.get("/api/messages").json()) == before            # silence changes status, it never sends


# ---------------------------------------------------------------- the re-ping is a deliberate click
def test_reping_is_refused_until_the_time_has_come_then_goes_once(hub):
    alert_ward(hub)
    assert hub.post("/api/wards/W7/reping").status_code == 409       # nothing is due yet
    advance(hub, 0.3)                                                # 18 min: only fragile homes are due (15)
    due = ward(hub)["reping_due"]
    assert 0 < due < 14
    r = hub.post("/api/wards/W7/reping").json()
    assert r["households"] == due
    assert hub.post("/api/wards/W7/reping").status_code == 409       # each home is re-pinged at most once
    advance(hub, 0.4)                                                # 42 min in: the normal homes are due now
    assert ward(hub)["reping_due"] > 0


def test_reping_skips_homes_that_replied_and_needs_an_alerted_ward(hub):
    assert hub.post("/api/wards/W7/reping").status_code == 409
    alert_ward(hub)
    hub.post("/api/sim/reply", json={"household_id": "H-014", "text": "2"})
    advance(hub, 0.6)
    n = hub.post("/api/wards/W7/reping").json()["households"]
    resent = {m["household_id"] for m in hub.get("/api/messages").json() if m["purpose"] == "alert"}
    assert n >= 1 and "H-014" in resent                              # alerted in round one
    pings = [m for m in hub.get("/api/messages").json() if m["purpose"] == "alert" and m["household_id"] == "H-014"]
    assert len(pings) == 1                                           # but not re-pinged: she replied


# ---------------------------------------------------------------- one flag for a whole silent ward
def test_most_of_a_ward_going_silent_is_one_unreachable_flag(hub):
    alert_ward(hub)
    assert ward(hub)["unreachable"] is False
    advance(hub, 2)
    w = ward(hub)
    assert w["unreachable"] is True and w["silent"] == 14
    tok = next(h["token"] for h in hub.get("/api/households").json() if h["id"] == "H-014")
    assert hub.get(f"/api/buddy/{tok}").json()["alerts"] == []        # no per-home alarms once the ward is flagged


def test_the_flag_clears_when_enough_homes_answer(hub):
    alert_ward(hub)
    advance(hub, 2)
    assert ward(hub)["unreachable"] is True
    for hid in ("H-001", "H-002", "H-003", "H-004", "H-005", "H-006"):
        hub.post("/api/sim/reply", json={"household_id": hid, "text": "1"})
    w = ward(hub)
    assert w["silent"] == 8 and w["unreachable"] is False             # 8 of 14 is 57%, under the 60% line


def test_a_small_number_of_silent_homes_is_not_an_outage(hub):
    alert_ward(hub)
    for hid in ("H-001", "H-002", "H-003", "H-004", "H-005", "H-006", "H-007", "H-008", "H-009"):
        hub.post("/api/sim/reply", json={"household_id": hid, "text": "1"})
    advance(hub, 2)
    w = ward(hub)
    assert w["silent"] == 5 and w["unreachable"] is False             # 5 of 14 homes silent


def test_the_outage_rule_ignores_a_ward_that_was_never_alerted(hub):
    advance(hub, 3)
    assert ward(hub)["unreachable"] is False and ward(hub, "W12")["unreachable"] is False


def test_the_outage_share_can_be_tuned(hub):
    alert_ward(hub)
    hub.put("/api/ranking/weights", json={"outage": {"min_homes": 20}})
    advance(hub, 2)
    assert ward(hub)["unreachable"] is False                          # fewer than 20 alerted homes


# ---------------------------------------------------------------- HUB CAN'T SEND is not WARD UNREACHABLE
@pytest.fixture
def live(tmp_path, phone, monkeypatch):
    settings = Settings(db_path=tmp_path / "t.db", sms_backend="gateway", sms_daily_limit=50, real_phones={"H-014": REAL_RESIDENT})
    monkeypatch.setattr(service, "make_gateway",
                        lambda s: GatewayBackend(s.gateway_url, "u", "p", transport=httpx.MockTransport(phone.handler)))
    with TestClient(create_app(settings)) as c:
        yield c


def test_practice_mode_can_always_send(hub):
    assert hub.get("/api/health").json()["hub_can_send"] == {"can_send": True, "problem": None}


def test_a_blind_hub_does_not_mark_the_ward_unreachable(live, phone):
    alert_ward(live)
    assert live.get("/api/health").json()["hub_can_send"]["can_send"] is True
    phone.fail = True
    for _ in range(3):
        live.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "x"})          # three real sends fail in a row
    assert live.get("/api/health").json()["hub_can_send"] == {"can_send": False, "problem": "the last 3 SMS the hub tried to send all failed"}
    advance(live, 2)
    w = ward(live)
    assert w["silent"] >= 11 and w["unreachable"] is False            # most homes look silent, but the HUB is the blind one
    phone.fail = False
    live.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "back"})            # the gateway works again
    assert live.get("/api/health").json()["hub_can_send"]["can_send"] is True
    assert ward(live)["unreachable"] is True                          # now the silence is believed


def test_an_unreachable_gateway_also_means_the_hub_cannot_send(live, phone, monkeypatch):
    selfcheck.record_gateway_health({"ok": False, "detail": "cannot reach gateway (ConnectError)"})
    assert selfcheck.hub_can_send(*_db(live)) == {"can_send": False, "problem": "cannot reach gateway (ConnectError)"}


def _db(client):
    from app.db.database import connect
    s = client.app.state.settings
    return connect(s.db_path), s


def test_a_home_that_never_got_the_alert_is_not_silent(live, phone):
    alert_ward(live)                                                  # H-014 is real: sent, but no delivery receipt arrives
    advance(live, 0.6)
    h = homes(live)["H-014"]
    assert h["status"] == "ALERTED" and h["delivered"] is False       # not delivered is not the same as silent
    w = ward(live)
    assert w["not_delivered"] == 1
