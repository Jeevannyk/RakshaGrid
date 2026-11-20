"""Automatic volunteer assignment. Practice mode only: nothing here can send a real SMS (the autouse safety net in
conftest.py stops any real-gateway call). The countdown clock is driven by hand, so no test waits real seconds."""
import pytest
from fastapi.testclient import TestClient

from app import autoassign
from app.config import Settings
from app.main import create_app


@pytest.fixture
def clock_box(monkeypatch):
    box = [1_000.0]
    monkeypatch.setattr(autoassign, "_now", lambda: box[0])
    return box


@pytest.fixture
def hub(tmp_path, clock_box):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        yield c


def queue(hub) -> dict:
    return {q["id"]: q for q in hub.get("/api/queue").json()["queue"]}


def tasks(hub) -> list[dict]:
    return hub.get("/api/tasks").json()


def silent_ward(hub):
    """Ward 7 Critical, alerted, then two hub hours with no replies: every home in it is silent."""
    hub.post("/api/sim/reset")
    hub.post("/api/sim/ward-state", json={"ward_id": "W7", "state": "CRITICAL"})
    hub.post("/api/sim/alert", json={"ward_id": "W7"})
    hub.post("/api/sim/clock", json={"advance_hours": 2})


def only_lakshmi_silent(hub):
    """Ward 7 alerted and two hub hours on, but every home except H-014 answered SAFE: one silent home, free volunteers."""
    hub.post("/api/sim/reset")
    hub.post("/api/sim/ward-state", json={"ward_id": "W7", "state": "CRITICAL"})
    hub.post("/api/sim/alert", json={"ward_id": "W7"})
    for q in queue(hub).values():
        if q["ward_id"] == "W7" and q["id"] != "H-014":
            hub.post("/api/sim/reply", json={"household_id": q["id"], "text": "1"})
    hub.post("/api/sim/clock", json={"advance_hours": 2})


def switch_on(hub, **kw):
    """Switch automation on with no simulated auto-YES and no cap, unless a test asks for them."""
    r = hub.put("/api/autoassign", json={"enabled": True, "stagger_s": 0, "sim_accept_s": 0, "max_auto": 20, **kw})
    assert r.status_code == 200
    return r.json()


# ---------------------------------------------------------------- on as shipped, and stoppable
def test_it_ships_switched_on_with_a_ten_second_countdown_and_a_cap_of_three():
    assert autoassign.SHIPPED["enabled"] is True
    assert autoassign.SHIPPED["delay_s"] == 10 and autoassign.SHIPPED["max_auto"] == 3


def test_a_fresh_hub_has_it_on_and_it_can_be_stopped(tmp_path, clock_box, monkeypatch):
    monkeypatch.setitem(autoassign.DEFAULTS, "enabled", autoassign.SHIPPED["enabled"])     # undo the test-suite's opt-out
    with TestClient(create_app(Settings(db_path=tmp_path / "fresh.db"))) as hub:
        assert hub.get("/api/autoassign").json()["enabled"] is True
        silent_ward(hub)
        queue(hub)
        assert hub.get("/api/autoassign").json()["pending"], "a silent critical ward should already be queued for volunteers"
        assert hub.put("/api/autoassign", json={"enabled": False}).json()["pending"] == []


def test_when_it_is_off_nothing_is_assigned(hub):
    silent_ward(hub)
    queue(hub)
    assert tasks(hub) == [] and hub.get("/api/autoassign").json()["pending"] == []


# ---------------------------------------------------------------- not instant
def test_an_assignment_waits_out_the_countdown_and_is_then_made(hub, clock_box):
    silent_ward(hub)
    q = queue(hub)                                               # the ranking while automation is still off
    switch_on(hub, delay_s=8)
    queue(hub)                                                   # tick: plans it, does not send it
    assert tasks(hub) == []
    pending = hub.get("/api/autoassign").json()["pending"]
    assert pending and pending[0]["seconds_left"] == 8
    top = max((r for r in q.values() if autoassign.needs_volunteer(r)), key=lambda r: r["score"])
    assert pending[0]["household_id"] == top["id"]

    clock_box[0] += 5
    queue(hub)
    assert tasks(hub) == [] and hub.get("/api/autoassign").json()["pending"][0]["seconds_left"] == 3

    clock_box[0] += 4                                            # the countdown has run out
    queue(hub)
    made = tasks(hub)
    assert made and all(t["auto"] for t in made)
    assert queue(hub)[top["id"]]["status"] == "DISPATCHED"


def test_switching_it_off_cancels_what_was_about_to_happen(hub, clock_box):
    silent_ward(hub)
    switch_on(hub, delay_s=8)
    queue(hub)
    assert hub.get("/api/autoassign").json()["pending"]
    state = hub.put("/api/autoassign", json={"enabled": False}).json()
    assert state["pending"] == []
    clock_box[0] += 60
    queue(hub)
    assert tasks(hub) == []


# ---------------------------------------------------------------- who gets whom
def test_the_most_urgent_household_gets_its_nearest_free_volunteer(hub, clock_box):
    silent_ward(hub)
    before = queue(hub)                                          # the ranking while automation is still off
    wanting = sorted((r for r in before.values() if autoassign.needs_volunteer(r)), key=lambda r: r["rank"])
    switch_on(hub, delay_s=0)
    queue(hub)
    made = {t["household"]["id"]: t for t in tasks(hub)}
    assert len(made) == 5                                        # five volunteers, five tasks, no volunteer twice
    assert len({t["volunteer"]["id"] for t in made.values()}) == 5
    assert set(made) == {r["id"] for r in wanting[:5]}           # the five most urgent, nobody lower first
    first = wanting[0]
    nearest = hub.get("/api/dispatch/candidates", params={"household_id": first["id"]}).json()[0]
    assert made[first["id"]]["volunteer"]["id"] == nearest["id"]


def test_the_task_sms_asks_the_volunteer_to_accept_and_is_one_sms(hub):
    silent_ward(hub)
    switch_on(hub, delay_s=0)
    queue(hub)
    sms = [m for m in hub.get("/api/messages").json() if m["role"] == "volunteer" and m["direction"] == "out"]
    assert sms and all("YES within 5 min" in m["body"] and "CANT" in m["body"] for m in sms)
    assert all(len(m["body"]) <= 160 and m["body"].isascii() and m["segments"] == 1 for m in sms)


@pytest.mark.parametrize("flag, kept_out", [("CHECKED_SAFE", True), ("NEED_VOLUNTEER", False)])
def test_the_buddy_can_veto_or_request_a_volunteer(flag, kept_out):
    base = {"status": "SILENT", "buddy_verdict": flag}
    assert autoassign.needs_volunteer(base) is (not kept_out)


@pytest.mark.parametrize("status, expected", [
    ("UNALERTED", False), ("ALERTED", False), ("REPLIED_SAFE", False), ("DISPATCHED", False), ("CLOSED", False),
    ("SILENT", True), ("REPLIED_HELP", True), ("ESCALATED", True),
])
def test_only_homes_that_need_a_visit_are_assigned(status, expected):
    assert autoassign.needs_volunteer({"status": status, "buddy_verdict": None}) is expected


def test_a_resident_who_asked_for_help_is_assigned_even_if_the_buddy_said_safe():
    assert autoassign.needs_volunteer({"status": "REPLIED_HELP", "buddy_verdict": "CHECKED_SAFE"}) is True


# ---------------------------------------------------------------- "within 5 minutes, otherwise the next one"
def test_cant_sends_the_household_to_the_next_nearest_volunteer(hub, clock_box):
    only_lakshmi_silent(hub)
    switch_on(hub, delay_s=0)
    queue(hub)
    first = next(t for t in tasks(hub) if t["household"]["id"] == "H-014")
    hub.post("/api/sim/volunteer-reply", json={"volunteer_id": first["volunteer"]["id"], "text": "CANT"})
    queue(hub)
    again = [t for t in tasks(hub) if t["household"]["id"] == "H-014" and t["status"] == "open"]
    assert len(again) == 1 and again[0]["auto"]
    assert again[0]["volunteer"]["id"] != first["volunteer"]["id"]
    order = [t["distance_km"] for t in sorted(tasks(hub), key=lambda t: t["id"]) if t["household"]["id"] == "H-014"]
    assert order == sorted(order)                                # each new offer is a little further away than the last


def test_no_answer_in_five_minutes_moves_it_on_and_the_silent_volunteer_is_skipped(hub, clock_box):
    only_lakshmi_silent(hub)
    switch_on(hub, delay_s=0)
    queue(hub)
    first = next(t for t in tasks(hub) if t["household"]["id"] == "H-014")
    assert first["accepted"] is False and first["accept_left_min"] is not None and first["accept_left_min"] <= 5

    hub.post("/api/sim/clock", json={"advance_hours": 0.1})      # six hub minutes, nobody replied YES
    queue(hub)
    by_id = {t["id"]: t for t in tasks(hub)}
    assert by_id[first["id"]]["status"] == "timeout"
    now_open = [t for t in tasks(hub) if t["household"]["id"] == "H-014" and t["status"] == "open"]
    assert len(now_open) == 1 and now_open[0]["volunteer"]["id"] != first["volunteer"]["id"]
    assert any("did not accept" in r["text"] for r in hub.get("/api/autoassign").json()["recent"])


def test_a_volunteer_who_did_not_answer_is_skipped_for_other_households_for_a_while(hub, clock_box):
    only_lakshmi_silent(hub)
    switch_on(hub, delay_s=0)
    queue(hub)
    first = next(t for t in tasks(hub) if t["household"]["id"] == "H-014")
    hub.post("/api/sim/reply", json={"household_id": "H-005", "text": "2"})      # another home now asks for help
    hub.post("/api/sim/clock", json={"advance_hours": 0.1})
    queue(hub)
    open_now = [t for t in tasks(hub) if t["status"] == "open"]
    assert all(t["volunteer"]["id"] != first["volunteer"]["id"] for t in open_now)


def test_yes_keeps_the_task_and_stops_the_timer(hub, clock_box):
    only_lakshmi_silent(hub)
    switch_on(hub, delay_s=0)
    queue(hub)
    first = next(t for t in tasks(hub) if t["household"]["id"] == "H-014")
    reply = hub.post("/api/sim/volunteer-reply", json={"volunteer_id": first["volunteer"]["id"], "text": "YES"}).json()
    assert reply["parsed_type"] == "ACCEPT"
    hub.post("/api/sim/clock", json={"advance_hours": 1})        # an hour later: far past five minutes
    queue(hub)
    same = next(t for t in tasks(hub) if t["id"] == first["id"])
    assert same["status"] == "open" and same["accepted"] is True and same["accept_left_min"] is None


def test_it_stops_when_every_volunteer_has_been_tried(hub, clock_box):
    silent_ward(hub)
    switch_on(hub, delay_s=0)
    for _ in range(6):                                           # more rounds than there are volunteers
        queue(hub)
        for t in [t for t in tasks(hub) if t["household"]["id"] == "H-014" and t["status"] == "open"]:
            hub.post("/api/sim/volunteer-reply", json={"volunteer_id": t["volunteer"]["id"], "text": "CANT"})
    queue(hub)
    tried = [t for t in tasks(hub) if t["household"]["id"] == "H-014"]
    assert len({t["volunteer"]["id"] for t in tried}) == len(tried) <= 5                 # nobody offered it twice
    assert not [t for t in tried if t["status"] == "open"]                               # and then it waits for a person
    assert queue(hub)["H-014"]["status"] == "ESCALATED"


def test_a_household_a_person_closed_is_never_assigned(hub, clock_box):
    silent_ward(hub)
    hub.post("/api/households/H-014/mark-safe")
    switch_on(hub, delay_s=0)
    queue(hub)
    assert all(t["household"]["id"] != "H-014" for t in tasks(hub))


# ---------------------------------------------------------------- the settings
def test_settings_are_validated_and_remembered(hub):
    assert hub.put("/api/autoassign", json={"delay_s": 999}).status_code == 422
    assert hub.put("/api/autoassign", json={"ack_timeout_min": 0}).status_code == 422
    s = switch_on(hub, delay_s=3, ack_timeout_min=2)
    assert (s["enabled"], s["delay_s"], s["ack_timeout_min"]) == (True, 3, 2)
    assert hub.get("/api/autoassign").json()["ack_timeout_min"] == 2


def test_a_manual_dispatch_is_unchanged_by_all_this(hub):
    silent_ward(hub)
    r = hub.post("/api/dispatch", json={"household_id": "H-014"}).json()
    task = next(t for t in tasks(hub) if t["id"] == r["task_id"])
    assert task["auto"] is False and task["accept_left_min"] is None
    sms = [m for m in hub.get("/api/messages").json() if m["role"] == "volunteer" and m["direction"] == "out"][-1]
    assert "Reply DONE or CANT" in sms["body"]


# ---------------------------------------------------------------- a critical ward does not wait for silence
def critical_only(hub, ward="W7", state="CRITICAL"):
    hub.post("/api/sim/reset")
    hub.post("/api/sim/ward-state", json={"ward_id": ward, "state": state})


def test_a_critical_ward_sends_volunteers_to_its_most_vulnerable_without_waiting_for_silence(hub, clock_box):
    critical_only(hub)                                           # nobody alerted, nobody silent, nobody has replied
    before = queue(hub)
    switch_on(hub, delay_s=0)
    queue(hub)
    sent = {t["household"]["id"] for t in tasks(hub)}
    flagged = sorted((r for r in before.values() if r["ward_id"] == "W7" and r["flags"]), key=lambda r: r["rank"])
    assert sent == {r["id"] for r in flagged[:5]}                # the five highest-ranked vulnerable homes in that ward
    assert all(before[h]["flags"] and before[h]["ward_id"] == "W7" for h in sent)


def test_a_watch_ward_or_a_healthy_home_does_not_trigger_it(hub, clock_box):
    critical_only(hub, state="WATCH")
    switch_on(hub, delay_s=0)
    queue(hub)
    assert tasks(hub) == []
    assert autoassign.needs_volunteer({"status": "UNALERTED", "buddy_verdict": None, "ward_state": "CRITICAL", "flags": []}) is False
    assert autoassign.needs_volunteer({"status": "REPLIED_SAFE", "buddy_verdict": None, "ward_state": "CRITICAL", "flags": ["bedridden"]}) is False
    assert autoassign.needs_volunteer({"status": "ALERTED", "buddy_verdict": "CHECKED_SAFE", "ward_state": "CRITICAL", "flags": ["bedridden"]}) is False


# ---------------------------------------------------------------- real phones are never automatic
@pytest.fixture
def hub_with_real_phones(tmp_path, clock_box):
    settings = Settings(db_path=tmp_path / "real.db", real_phones={"H-014": "+919876500014", "V-02": "+919876500002"})
    with TestClient(create_app(settings)) as c:                  # simulator backend: nothing real can be sent
        yield c


def test_the_real_household_and_the_real_volunteer_are_left_for_a_person(hub_with_real_phones, clock_box):
    hub = hub_with_real_phones
    critical_only(hub)
    switch_on(hub, delay_s=0)
    queue(hub)
    made = tasks(hub)
    assert made, "the simulated homes should still be assigned"
    assert all(t["household"]["id"] != "H-014" for t in made)                         # Lakshmi Amma: by hand
    assert all(t["volunteer"]["id"] != "V-02" for t in made)                          # Rohan: by hand
    assert all(t["volunteer"]["is_simulated"] for t in made)
    state = hub.get("/api/autoassign").json()
    assert all(p["household_id"] != "H-014" and p["volunteer_id"] != "V-02" for p in state["pending"])
    assert queue(hub)["H-014"]["status"] != "DISPATCHED"


def test_the_real_pair_can_still_be_matched_by_hand_while_automation_runs(hub_with_real_phones, clock_box):
    hub = hub_with_real_phones
    critical_only(hub)
    switch_on(hub, delay_s=0)
    queue(hub)
    r = hub.post("/api/dispatch", json={"household_id": "H-014", "volunteer_id": "V-02"})
    assert r.status_code == 200 and r.json()["volunteer"]["id"] == "V-02"
    task = next(t for t in tasks(hub) if t["id"] == r.json()["task_id"])
    assert task["auto"] is False                                                      # a manual task: no accept timer
    hub.post("/api/sim/clock", json={"advance_hours": 1})
    queue(hub)
    assert next(t for t in tasks(hub) if t["id"] == task["id"])["status"] == "open"   # automation did not take it back


# ---------------------------------------------------------------- one after another, and simulated volunteers say YES
def test_assignments_are_staggered_so_they_can_be_watched(hub, clock_box):
    critical_only(hub)
    switch_on(hub, delay_s=5, stagger_s=2)
    queue(hub)
    left = [p["seconds_left"] for p in hub.get("/api/autoassign").json()["pending"]]
    assert left[:3] == [5, 7, 9] and all(p["total_s"] >= 5 for p in hub.get("/api/autoassign").json()["pending"])
    clock_box[0] += 6
    queue(hub)
    assert len(tasks(hub)) == 1                                  # only the first is due
    clock_box[0] += 2
    queue(hub)
    assert len(tasks(hub)) == 2


def test_a_simulated_volunteer_replies_yes_by_itself_through_the_normal_reply_path(hub, clock_box):
    critical_only(hub)
    switch_on(hub, delay_s=0, sim_accept_s=4)
    queue(hub)
    first = tasks(hub)[0]
    assert first["accepted"] is False
    clock_box[0] += 5
    queue(hub)
    again = next(t for t in tasks(hub) if t["id"] == first["id"])
    assert again["accepted"] is True and again["accept_left_min"] is None
    yes = [m for m in hub.get("/api/messages").json() if m["direction"] == "in" and m["role"] == "volunteer" and m["parsed_type"] == "ACCEPT"]
    assert yes and yes[0]["channel"] == "sim"
    assert any("accepted and is on the way" in r["text"] for r in hub.get("/api/autoassign").json()["recent"])


def test_sim_accept_zero_lets_the_five_minute_timeout_be_shown(hub, clock_box):
    critical_only(hub)
    switch_on(hub, delay_s=0, sim_accept_s=0)
    queue(hub)
    first = tasks(hub)[0]
    clock_box[0] += 60
    hub.post("/api/sim/clock", json={"advance_hours": 0.1})
    queue(hub)
    assert next(t for t in tasks(hub) if t["id"] == first["id"])["status"] == "timeout"


# ---------------------------------------------------------------- at most three at a time
def test_as_shipped_three_are_assigned_one_by_one_and_the_rest_wait_for_a_person(tmp_path, clock_box, monkeypatch):
    monkeypatch.setitem(autoassign.DEFAULTS, "enabled", True)
    with TestClient(create_app(Settings(db_path=tmp_path / "cap.db"))) as hub:
        critical_only(hub)
        queue(hub)
        state = hub.get("/api/autoassign").json()
        assert sorted(p["seconds_left"] for p in state["pending"]) == [10, 14, 18]               # 10 s, then one every 4 s
        assert state["recent"] == []                                                              # nothing is claimed before it happens
        order = [p["household_id"] for p in state["pending"]]
        ranks = queue(hub)
        assert [ranks[h]["rank"] for h in order] == sorted(ranks[h]["rank"] for h in order)       # the most urgent goes first

        clock_box[0] += 11
        queue(hub)
        assert len(tasks(hub)) == 1 and tasks(hub)[0]["household"]["id"] == order[0]
        clock_box[0] += 4
        queue(hub)
        assert len(tasks(hub)) == 2
        clock_box[0] += 4
        queue(hub)
        made = tasks(hub)
        assert len(made) == 3 and all(t["auto"] for t in made)
        after = hub.get("/api/autoassign").json()
        assert after["open_auto"] == 3 and after["pending"] == [] and after["waiting"] > 0       # more homes need one; a person assigns them
        queue(hub)
        assert len(tasks(hub)) == 3                                                               # the cap holds on the next refresh
        free = next(c for c in hub.get("/api/dispatch/candidates", params={"household_id": made[0]["household"]["id"]}).json() if c["eligible"])
        other = next(q for q in queue(hub).values() if q["status"] != "DISPATCHED" and q["ward_id"] == "W7")
        assert hub.post("/api/dispatch", json={"household_id": other["id"], "volunteer_id": free["id"]}).status_code == 200


def test_old_events_are_not_shown_after_a_reset_a_replay_or_a_restart(tmp_path, clock_box, monkeypatch):
    monkeypatch.setitem(autoassign.DEFAULTS, "enabled", True)
    db = tmp_path / "ep.db"
    with TestClient(create_app(Settings(db_path=db))) as hub:
        critical_only(hub)
        switch_on(hub, delay_s=0, max_auto=2)
        queue(hub)
        assert hub.get("/api/autoassign").json()["recent"]                                       # it did things
        hub.post("/api/sim/reset")
        state = hub.get("/api/autoassign").json()
        assert state["recent"] == [] and state["pending"] == [] and state["open_auto"] == 0     # a reset starts the panel empty
        critical_only(hub)
        queue(hub)
        assert hub.get("/api/autoassign").json()["recent"]                                       # and new events show again
        hub.post("/api/sim/replay/start", json={"duration_s": 60})
        assert hub.get("/api/autoassign").json()["recent"] == []                                 # a new flood starts empty too
        critical_only(hub)
        queue(hub)
        assert hub.get("/api/autoassign").json()["recent"]
    with TestClient(create_app(Settings(db_path=db))) as again:                                   # the hub is restarted
        state = again.get("/api/autoassign").json()
        assert state["recent"] == [] and state["pending"] == []


def test_the_cap_frees_a_slot_when_a_task_is_done(hub, clock_box):
    critical_only(hub)
    switch_on(hub, delay_s=0, max_auto=2)
    queue(hub)
    first = tasks(hub)
    assert len(first) == 2
    hub.post("/api/sim/volunteer-reply", json={"volunteer_id": first[0]["volunteer"]["id"], "text": "DONE"})
    queue(hub)
    assert len([t for t in tasks(hub) if t["status"] == "open"]) == 2          # one finished, so one more is sent


# ---------------------------------------------------------------- Send now
def test_send_now_skips_the_countdown(hub, clock_box):
    critical_only(hub)
    switch_on(hub, delay_s=10, max_auto=3)
    queue(hub)
    assert tasks(hub) == [] and len(hub.get("/api/autoassign").json()["pending"]) == 3
    r = hub.post("/api/autoassign/send-now")
    assert r.status_code == 200 and r.json()["sent"] == 3 and r.json()["pending"] == []
    assert len(tasks(hub)) == 3 and all(t["auto"] for t in tasks(hub))
    assert any(e["action"] == "assigned" for e in r.json()["recent"])


def test_send_now_works_before_the_first_refresh_has_planned_anything(hub, clock_box):
    critical_only(hub)
    switch_on(hub, delay_s=10, max_auto=2)
    r = hub.post("/api/autoassign/send-now")                      # no /api/queue call yet: nothing was pending
    assert r.status_code == 200 and r.json()["sent"] == 2


def test_send_now_is_refused_while_stopped(hub):
    critical_only(hub)
    hub.put("/api/autoassign", json={"enabled": False})
    r = hub.post("/api/autoassign/send-now")
    assert r.status_code == 409 and tasks(hub) == []


def test_send_now_never_touches_the_real_pair(hub_with_real_phones, clock_box):
    hub = hub_with_real_phones
    critical_only(hub)
    switch_on(hub, delay_s=10, max_auto=20)
    hub.post("/api/autoassign/send-now")
    assert all(t["household"]["id"] != "H-014" and t["volunteer"]["id"] != "V-02" for t in tasks(hub))


def test_stop_cancels_pending_and_send_now_then_does_nothing(hub, clock_box):
    critical_only(hub)
    switch_on(hub, delay_s=10)
    queue(hub)
    assert hub.get("/api/autoassign").json()["pending"]
    assert hub.put("/api/autoassign", json={"enabled": False}).json()["pending"] == []
    clock_box[0] += 30
    queue(hub)
    assert tasks(hub) == []
