"""The scripted flood replay and the printable visit list. Nothing here can send an SMS."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import selfcheck
from app.config import Settings
from app.db.database import connect, get_config, set_config
from app.main import create_app


@pytest.fixture(autouse=True)
def _fresh_self_check():
    selfcheck.reset()


@pytest.fixture
def hub(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        c.state_db = tmp_path / "t.db"
        c.post("/api/sim/reset")
        yield c


def wards(hub) -> dict:
    return {w["id"]: w for w in hub.get("/api/queue").json()["wards"]}


def replay_has_run_for(hub, seconds):
    """Pretend the replay started `seconds` ago, so a test does not have to wait in real time."""
    conn = connect(hub.state_db)
    try:
        state = json.loads(get_config(conn, "replay"))
        state["started"] = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()
        set_config(conn, "replay", json.dumps(state))
    finally:
        conn.close()


# ---------------------------------------------------------------- the replay
def test_the_replay_lists_its_scenario_and_starts_calm(hub):
    r = hub.get("/api/sim/replay").json()
    assert r["running"] is False and "flood_replay" in r["scenarios"]
    s = hub.post("/api/sim/replay/start", json={"duration_s": 60}).json()
    assert s["running"] is True and s["name"] == "flood_replay"
    assert wards(hub)["W7"]["risk_state"] == "NORMAL"                # at the very start the river is low


def test_halfway_through_ward_7_is_critical_and_ward_12_is_on_watch(hub):
    hub.post("/api/sim/replay/start", json={"duration_s": 60})
    replay_has_run_for(hub, 30)                                      # half the timeline: scenario minute 180
    w = wards(hub)
    assert w["W7"]["risk_state"] == "CRITICAL" and w["W7"]["risk"]["eta_hours"] is not None
    assert w["W12"]["risk_state"] == "WATCH"                         # heavy rain, river still far from its flood mark
    assert w["W18"]["risk_state"] == "NORMAL"                        # not part of the scenario


def test_three_homes_report_water_in_the_replay_through_the_normal_reply_path(hub):
    hub.post("/api/sim/replay/start", json={"duration_s": 60})
    replay_has_run_for(hub, 28)                                      # minute 168: the three events are due
    wards(hub)
    water = [m for m in hub.get("/api/messages").json() if m["parsed_type"] == "WATER"]
    assert {m["household_id"] for m in water} == {"H-002", "H-003", "H-004"}
    assert {m["channel"] for m in water} == {"sim"}                  # virtual handsets, never an SMS
    assert wards(hub)["W7"]["risk"]["water_reports"] == 3


def test_the_replay_finishes_and_applies_everything_once(hub):
    hub.post("/api/sim/replay/start", json={"duration_s": 60})
    replay_has_run_for(hub, 600)
    wards(hub)
    wards(hub)                                                       # more polls must not repeat readings
    s = hub.get("/api/sim/replay").json()
    assert s["finished"] is True and s["running"] is False and s["progress"] == 1.0
    conn = connect(hub.state_db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM readings WHERE source = 'replay'").fetchone()[0] == 14
    finally:
        conn.close()


def test_a_replay_gives_a_pinned_ward_back_to_the_engine_and_restarting_starts_clean(hub):
    hub.post("/api/wards/W7/state", json={"state": "WATCH"})         # a person had pinned it
    hub.post("/api/sim/replay/start", json={"duration_s": 60})
    assert wards(hub)["W7"]["manual"] is False
    replay_has_run_for(hub, 30)
    assert wards(hub)["W7"]["risk_state"] == "CRITICAL"
    hub.post("/api/sim/replay/start", json={"duration_s": 60})       # play it again
    assert wards(hub)["W7"]["risk_state"] == "NORMAL"


def test_stop_and_reset_end_a_replay(hub):
    hub.post("/api/sim/replay/start", json={"duration_s": 60})
    assert hub.post("/api/sim/replay/stop").json() == {"running": False}
    assert hub.get("/api/sim/replay").json()["running"] is False
    hub.post("/api/sim/replay/start", json={"duration_s": 60})
    hub.post("/api/sim/reset")
    assert hub.get("/api/sim/replay").json()["running"] is False


def test_unknown_or_hostile_scenario_names_are_refused(hub):
    assert hub.post("/api/sim/replay/start", json={"scenario": "nope"}).status_code == 404
    assert hub.post("/api/sim/replay/start", json={"scenario": "../seed/wards"}).status_code == 404
    assert hub.post("/api/sim/replay/start", json={"duration_s": 1}).status_code == 422


def test_a_replay_sends_no_sms_at_all(hub):
    hub.post("/api/sim/replay/start", json={"duration_s": 60})
    replay_has_run_for(hub, 600)
    wards(hub)
    assert [m for m in hub.get("/api/messages").json() if m["direction"] == "out"] == []
    assert hub.get("/api/health").json()["sms_used_24h"] == 0


# ---------------------------------------------------------------- the visit list
def test_the_visit_list_is_the_ranked_registry_for_one_ward(hub):
    hub.post("/api/wards/W7/state", json={"state": "CRITICAL"})
    r = hub.get("/api/visit-list", params={"ward_id": "W7"}).json()
    assert r["ward"]["id"] == "W7" and len(r["households"]) == 14
    assert [h["rank"] for h in r["households"]] == list(range(1, 15))
    first = r["households"][0]
    assert first["address"] and "reason" in first and first["flags"]
    scores_in_order = [h["id"] for h in r["households"]]
    assert "H-014" in scores_in_order[:3]                            # bedridden, Critical ward: near the top without any reply


def test_the_visit_list_works_with_every_phone_silent_and_leaves_out_closed_homes(hub):
    hub.post("/api/wards/W7/state", json={"state": "CRITICAL"})
    hub.post("/api/wards/W7/alert")
    hub.post("/api/sim/clock", json={"advance_hours": 2})
    hub.post("/api/households/H-005/mark-safe")
    r = hub.get("/api/visit-list", params={"ward_id": "W7"}).json()
    assert r["ward"]["unreachable"] is True
    assert len(r["households"]) == 13 and "H-005" not in [h["id"] for h in r["households"]]


def test_the_visit_list_page_and_bad_ward(hub):
    assert hub.get("/visit-list/W7").status_code == 200
    assert hub.get("/api/visit-list", params={"ward_id": "W99"}).status_code == 404
