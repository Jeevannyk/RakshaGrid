"""Replies, the ranked queue and the simulator, end to end through the API.

The hub runs in simulator mode here, so no SMS is possible, real or otherwise.
"""
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

REAL_NUMBER = "+919876500014"


@pytest.fixture
def hub(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        yield c


def queue(hub) -> dict:
    return {q["id"]: q for q in hub.get("/api/queue").json()["queue"]}


def prepare(hub):
    """Ward 7 turns Critical and its households are alerted (virtually)."""
    hub.post("/api/sim/reset")
    hub.post("/api/sim/ward-state", json={"ward_id": "W7", "state": "CRITICAL"})
    return hub.post("/api/sim/alert", json={"ward_id": "W7"}).json()


def reply(hub, household, text):
    return hub.post("/api/sim/reply", json={"household_id": household, "text": text}).json()


def test_fresh_registry_ranks_by_vulnerability_alone(hub):
    hub.post("/api/sim/reset")
    q = queue(hub)
    assert len(q) == 36
    assert q["H-014"]["score"] == 5.37 and q["H-014"]["reason"] == "bedridden + elderly alone"   # 5 + 0.1 x 3 + age 82 (0.066); nobody has replied
    assert q["H-006"]["score"] == 5.08                                                      # bedridden alone, age 87: only the age bonus
    assert q["H-014"]["rank"] < q["H-006"]["rank"]                                          # the extra flag outweighs the extra five years
    assert q["H-014"]["rank"] <= 7                                                          # the bedridden are at the top


def test_critical_ward_and_two_hours_of_silence_gives_the_plan_example(hub):
    prepare(hub)
    hub.post("/api/sim/clock", json={"advance_hours": 2})
    lakshmi = queue(hub)["H-014"]
    assert abs(lakshmi["score"] - 42.93) < 0.1                                              # 5.366 x 4 x 2.0
    assert lakshmi["reason"] == "bedridden + elderly alone · Critical · silent 2 h"


def test_alerting_a_ward_sends_no_sms_and_touches_only_that_ward(hub):
    result = prepare(hub)
    assert result["alerted"] == 14
    assert hub.get("/api/messages").json() == []
    assert queue(hub)["H-020"]["status"] == "UNALERTED"                                     # a household in another ward


def test_help_reply_updates_the_household_and_the_queue(hub):
    prepare(hub)
    msg = reply(hub, "H-005", "2")                                                          # Ramesh, elderly alone
    assert msg["parsed_type"] == "HELP" and msg["channel"] == "sim" and msg["role"] == "resident"
    ramesh = queue(hub)["H-005"]
    assert ramesh["status"] == "REPLIED_HELP" and ramesh["reason"].startswith("HELP")
    assert abs(ramesh["score"] - 18.0) < 0.5                                                # about 3 x 4 x 1 x 1.5, plus a small age bonus


def test_safe_reply_lowers_priority_but_keeps_the_household_listed(hub):
    prepare(hub)
    before = queue(hub)["H-001"]["score"]                                                   # disabled: about 16
    reply(hub, "H-001", "1")
    after = queue(hub)["H-001"]
    assert after["status"] == "REPLIED_SAFE" and after["score"] < before / 3
    assert "H-001" in queue(hub)                                                            # never removed automatically


def test_water_report_records_the_level(hub):
    prepare(hub)
    reply(hub, "H-005", "3 2")
    row = queue(hub)["H-005"]
    assert "knee-deep" in row["reason"]


def test_unrecognised_text_changes_nothing(hub):
    prepare(hub)
    msg = reply(hub, "H-005", "hello there")
    assert msg["parsed_type"] == "UNKNOWN"
    assert queue(hub)["H-005"]["status"] == "ALERTED"


def test_buddy_reply_raises_priority(hub):
    prepare(hub)
    base = queue(hub)["H-005"]["score"]
    hub.post("/api/sim/buddy-reply", json={"household_id": "H-005", "text": "need volunteer"})
    row = queue(hub)["H-005"]
    assert "buddy: needs volunteer" in row["reason"] and row["score"] > base * 1.4


def test_a_new_alert_clears_earlier_replies(hub):
    prepare(hub)
    reply(hub, "H-005", "1")
    hub.post("/api/sim/alert", json={"ward_id": "W7"})
    assert queue(hub)["H-005"]["status"] == "ALERTED"


def test_reset_returns_everything_to_the_start(hub):
    prepare(hub)
    reply(hub, "H-005", "2")
    hub.post("/api/sim/reset")
    assert {q["status"] for q in queue(hub).values()} == {"UNALERTED"}
    assert {w["risk_state"] for w in hub.get("/api/queue").json()["wards"]} == {"NORMAL"}


def test_volunteer_done_is_parsed_but_changes_no_household(hub):
    prepare(hub)
    hub.post("/api/sim/incoming", json={"from": "+910000020002", "text": "DONE"})
    last = hub.get("/api/messages").json()[-1]
    assert last["role"] == "volunteer" and last["parsed_type"] == "DONE"
    assert queue(hub)["H-014"]["status"] == "ALERTED"


def test_unknown_household_is_a_clear_404(hub):
    assert hub.post("/api/sim/reply", json={"household_id": "H-999", "text": "1"}).status_code == 404
    assert hub.post("/api/sim/ward-state", json={"ward_id": "W7", "state": "PANIC"}).status_code == 400


def test_weights_can_be_tuned_without_code(hub):
    prepare(hub)
    before = queue(hub)["H-014"]["score"]
    hub.put("/api/ranking/weights", json={"risk": {"CRITICAL": 8}})
    assert abs(queue(hub)["H-014"]["score"] - before * 2) < 0.1
    assert hub.get("/api/ranking/weights").json()["risk"]["CRITICAL"] == 8


def test_clock_can_be_sped_up(hub):
    assert hub.post("/api/sim/clock", json={"scale": 30}).json()["scale"] == 30
    assert hub.post("/api/sim/clock", json={"scale": 0}).status_code == 422
    hub.post("/api/sim/reset")
    assert hub.get("/api/queue").json()["clock"]["scale"] == 1


def test_real_sms_replies_are_rate_limited_but_the_simulator_is_not(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", real_phones={"H-014": REAL_NUMBER})
    with TestClient(create_app(settings)) as c:
        for i in range(4):
            c.post("/webhook/gateway", json={"id": f"e{i}", "event": "sms:received",
                                              "payload": {"message": "2", "sender": REAL_NUMBER}})
        kinds = [m["parsed_type"] for m in c.get("/api/messages").json()]
        assert kinds == ["HELP", "HELP", "HELP", "RATE_LIMITED"]
        for _ in range(6):                                                                   # virtual handsets are exempt
            c.post("/api/sim/reply", json={"household_id": "H-005", "text": "2"})
        assert [m["parsed_type"] for m in c.get("/api/messages").json()][-6:] == ["HELP"] * 6


def test_real_sms_reply_takes_the_same_path_as_a_virtual_one(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", real_phones={"H-014": REAL_NUMBER})
    with TestClient(create_app(settings)) as c:
        c.post("/webhook/gateway", json={"id": "r1", "event": "sms:received",
                                          "payload": {"message": "HELP", "sender": REAL_NUMBER}})
        row = {q["id"]: q for q in c.get("/api/queue").json()["queue"]}["H-014"]
        assert row["status"] == "REPLIED_HELP" and row["reason"].startswith("HELP")
