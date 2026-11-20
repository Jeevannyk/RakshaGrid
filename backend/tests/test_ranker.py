"""The scoring rules. Pure functions: no database and no SMS."""
import copy
from datetime import datetime, timedelta, timezone

from app.ranker.ranker import rank, score_household, top_flag
from app.ranker.weights import DEFAULTS

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
W = copy.deepcopy(DEFAULTS)


def ago(**kw) -> str:
    return (NOW - timedelta(**kw)).isoformat()


def house(flags=(), **kw) -> dict:
    base = {"id": "H-1", "vulnerability_flags": list(flags), "status": "UNALERTED", "last_delivered_at": None,
            "last_reply_at": None, "last_reply_type": None, "water_level": None, "buddy_verdict": None}
    return {**base, **kw}


def score(h, ward="NORMAL"):
    return score_household(h, ward, NOW, W)


def test_the_worked_example_from_the_plan():
    # bedridden (5) x Critical (4) x silent 2 h (T = 2.0) = 40
    s = score(house(["bedridden"], status="ALERTED", last_delivered_at=ago(hours=2)), "CRITICAL")
    assert s["score"] == 40.0
    assert s["reason"] == "bedridden · Critical · silent 2 h"
    assert s["factors"] == {"V": 5, "R": 4, "T": 2.0, "reply": 1.0}


def test_nobody_needs_to_reply_to_be_ranked():
    s = score(house(["bedridden"]), "CRITICAL")                 # never alerted, never replied
    assert s["score"] == 20.0 and "bedridden" in s["reason"]


def test_a_silent_bedridden_person_outranks_a_healthy_person_who_asked_for_help():
    silent = score(house(["bedridden"], status="ALERTED", last_delivered_at=ago(hours=2)), "CRITICAL")
    asked = score(house([], status="REPLIED_HELP", last_reply_type="HELP", last_reply_at=ago(minutes=1)), "CRITICAL")
    assert asked["score"] == 6.0 and asked["reason"] == "HELP · Critical"
    assert silent["score"] > asked["score"]


def test_the_most_serious_flag_counts():
    assert top_flag(["elderly_alone", "bedridden", "chronic_illness"], W) == ("bedridden", 5)
    assert top_flag([], W) == (None, 1)
    assert top_flag(["something_new"], W) == (None, 1)


def test_more_flags_score_higher_within_the_same_tier():
    one = score(house(["bedridden"]))
    two = score(house(["bedridden", "elderly_alone"]))          # 5 + 0.1 x 3
    three = score(house(["bedridden", "elderly_alone", "dementia"]))   # 5 + 0.1 x (3 + 4)
    assert (one["score"], two["score"], three["score"]) == (5.0, 5.3, 5.7)
    assert two["reason"] == "bedridden + elderly alone" and three["factors"]["V"] == 5.7


def test_a_heavier_extra_flag_counts_for_more_than_a_light_one():
    assert score(house(["bedridden", "dementia"]))["score"] > score(house(["bedridden", "chronic_illness"]))["score"]


def test_extra_flags_never_jump_a_whole_tier():
    stacked = score(house(["disabled", "infant", "pregnant", "dementia", "elderly_alone", "chronic_illness"]))
    assert stacked["factors"]["V"] < 5 == score(house(["bedridden"]))["factors"]["V"]     # bonus capped at 0.9


def test_duplicate_and_unknown_flags_add_nothing():
    assert score(house(["bedridden", "bedridden", "something_new"]))["score"] == 5.0


def test_the_bonus_can_be_tuned_or_switched_off():
    off = copy.deepcopy(W)
    off["compound"]["per_point"] = 0
    assert score_household(house(["bedridden", "dementia"]), "NORMAL", NOW, off)["score"] == 5.0


def test_the_older_of_two_otherwise_identical_people_ranks_higher():
    old = score(house(["bedridden"], age=87))                   # 5 + 0.003 x 27 = 5.081
    young = score(house(["bedridden"], age=69))                 # 5 + 0.003 x 9  = 5.027
    assert old["factors"]["V"] == 5.081 and young["factors"]["V"] == 5.027
    assert old["score"] > young["score"]
    assert score(house(["bedridden"], age=50))["score"] == 5.0 == score(house(["bedridden"]))["score"]   # under 60 or unknown: nothing


def test_age_is_capped_and_never_overtakes_a_flag_or_a_tier():
    assert score(house(["bedridden"], age=120))["factors"]["V"] == 5.09                   # cap 0.09
    assert score(house(["disabled"], age=120))["factors"]["V"] < 5.0                      # still below a lone bedridden
    assert score(house(["bedridden", "chronic_illness"], age=60))["score"] > score(house(["bedridden"], age=120))["score"]   # a flag beats any age


def test_age_can_be_tuned_or_switched_off():
    off = copy.deepcopy(W)
    off["age"]["per_year"] = 0
    assert score_household(house(["bedridden"], age=90), "NORMAL", NOW, off)["score"] == 5.0


def test_silence_is_capped_at_six_hours():
    six = score(house([], status="ALERTED", last_delivered_at=ago(hours=6)))
    ten = score(house([], status="ALERTED", last_delivered_at=ago(hours=10)))
    assert six["factors"]["T"] == ten["factors"]["T"] == 4.0


def test_not_alerted_is_not_silent():
    s = score(house(["bedridden"], status="UNALERTED", last_delivered_at=None))
    assert s["silent_hours"] == 0 and "silent" not in s["reason"]


def test_safe_reply_lowers_the_score_then_expires():
    fresh = score(house(["bedridden"], status="REPLIED_SAFE", last_reply_type="SAFE", last_reply_at=ago(minutes=10),
                        last_delivered_at=ago(hours=1)), "CRITICAL")
    assert fresh["score"] == 6.0 and "replied safe" in fresh["reason"]      # 5 x 4 x 1 x 0.3
    old = score(house(["bedridden"], status="REPLIED_SAFE", last_reply_type="SAFE", last_reply_at=ago(hours=4),
                      last_delivered_at=ago(hours=6)), "CRITICAL")
    assert old["factors"]["reply"] == 1.0 and "re-check due" in old["reason"]
    assert old["score"] > 20                                                 # silent again since the old reply


def test_help_and_water_mean_in_contact_not_silent():
    h = score(house(["elderly_alone"], status="REPLIED_HELP", last_reply_type="HELP", last_reply_at=ago(minutes=1),
                    last_delivered_at=ago(hours=3)), "CRITICAL")
    assert h["silent_hours"] == 0 and h["score"] == 18.0                     # 3 x 4 x 1 x 1.5
    w = score(house([], last_reply_type="WATER", water_level=2, last_reply_at=ago(minutes=1)), "CRITICAL")
    assert w["score"] == 5.0 and "knee-deep" in w["reason"]                  # 1 x 4 x 1 x 1.25


def test_buddy_can_raise_the_score():
    s = score(house(["bedridden"], buddy_verdict="NEED_VOLUNTEER"), "CRITICAL")
    assert s["score"] == 30.0 and "buddy: needs volunteer" in s["reason"]


def test_buddy_checked_safe_lowers_the_score_only_when_the_resident_has_not_asked_for_help():
    quiet = score(house(["bedridden"], buddy_verdict="CHECKED_SAFE"), "CRITICAL")
    assert quiet["score"] == 10.0
    asked = score(house(["bedridden"], buddy_verdict="CHECKED_SAFE", last_reply_type="HELP",
                        last_reply_at=ago(minutes=1)), "CRITICAL")
    assert asked["score"] == 30.0                                            # HELP is never undone by someone else


def test_ward_risk_scales_the_score():
    h = house(["disabled"])
    assert [score(h, w)["score"] for w in ("NORMAL", "WATCH", "CRITICAL")] == [4.0, 8.0, 16.0]


def test_plain_household_has_a_plain_reason():
    assert score(house())["reason"] == "registered household"


def test_ties_go_to_the_more_vulnerable_then_the_longer_silence_then_the_id():
    a = {**score(house(["bedridden"])), "id": "H-2"}                         # 5 x 1
    b = {**score(house(["disabled"])), "id": "H-1"}                          # 4 x 1
    ranked = rank([b, a])
    assert [r["id"] for r in ranked] == ["H-2", "H-1"] and [r["rank"] for r in ranked] == [1, 2]
    x = {"id": "H-9", "score": 10.0, "factors": {"V": 5}, "silent_hours": 1.0}
    y = {"id": "H-3", "score": 10.0, "factors": {"V": 5}, "silent_hours": 1.0}
    z = {"id": "H-5", "score": 10.0, "factors": {"V": 4}, "silent_hours": 9.0}
    assert [r["id"] for r in rank([z, x, y])] == ["H-3", "H-9", "H-5"]
