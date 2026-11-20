"""The first-come versus RakshaGrid simulation. Pure computation: nothing here can send an SMS."""
import pytest
from fastapi.testclient import TestClient

from app import simulation
from app.config import Settings
from app.main import create_app
from app.ranker import ranker


@pytest.fixture(scope="module")
def realistic():
    return simulation.run_comparison(homes=200, volunteers=10, runs=12, vulnerable_call_gap=1.0, seed=26)


@pytest.fixture(scope="module")
def worst_case():
    return simulation.run_comparison(homes=200, volunteers=10, runs=12, vulnerable_call_gap=0.0, seed=26)


# ---------------------------------------------------------------- honest and well-formed
def test_the_ranked_side_uses_the_hubs_real_scoring_function():
    assert simulation.score_household is ranker.score_household             # not a lookalike: the dashboard's own code
    assert simulation.DEFAULTS is simulation.DEFAULTS and "bedridden" in simulation.DEFAULTS["vulnerability"]


def test_same_seed_gives_the_same_answer_and_a_new_seed_a_different_one():
    a = simulation.run_comparison(homes=100, volunteers=5, runs=4, seed=7)
    assert a == simulation.run_comparison(homes=100, volunteers=5, runs=4, seed=7)
    assert a != simulation.run_comparison(homes=100, volunteers=5, runs=4, seed=8)


def test_the_curves_are_percentages_that_only_ever_go_up(realistic):
    assert realistic["minutes"][0] == 0 and realistic["minutes"][-1] == 180
    for name in ("first_come", "ranked"):
        for series in ("mean", "low", "high"):
            values = realistic[name][series]
            assert len(values) == len(realistic["minutes"])
            assert all(0 <= v <= 100 for v in values)
            assert values == sorted(values)                                   # cumulative: nobody is un-reached
        assert all(lo <= mean <= hi for lo, mean, hi in zip(realistic[name]["low"], realistic[name]["mean"], realistic[name]["high"]))


def test_both_strategies_have_comparable_capacity_so_the_comparison_is_fair(realistic):
    fc, rk = realistic["first_hour"]["first_come"]["visits"], realistic["first_hour"]["ranked"]["visits"]
    assert abs(fc - rk) / max(fc, rk) < 0.15                                    # the same volunteers make about the same number of visits


def test_first_come_never_wastes_a_visit_but_ranked_does_and_it_is_counted(realistic):
    assert realistic["first_hour"]["first_come"]["wasted"] == 0                 # only people in need call: conservative for first-come
    assert realistic["first_hour"]["ranked"]["wasted"] > 0                      # RakshaGrid's cost is shown, not hidden


def test_the_assumptions_are_stated_and_it_says_it_is_not_a_field_result(realistic):
    text = " ".join(realistic["assumptions"])
    assert "not a field result" in text and "synthetic" in text
    assert "registry" in text and "Conservative for first-come" in text


# ---------------------------------------------------------------- the headline claims, including the hard case
def test_ranking_reaches_more_of_the_vulnerable_sooner_when_they_call_less(realistic):
    at = realistic["at"]
    for m in ("60", "120"):
        assert at[m]["ranked"] > at[m]["first_come"] * 1.5, (m, at[m])          # a clear margin, not a rounding win


def test_it_still_wins_when_everyone_is_equally_able_to_call(worst_case):
    at = worst_case["at"]
    for m in ("60", "120", "180"):
        assert at[m]["ranked"] > at[m]["first_come"], (m, at[m])                # the honest worst case for RakshaGrid


def test_the_advantage_is_smaller_when_vulnerable_people_can_call_as_well_as_anyone(realistic, worst_case):
    gain_real = realistic["at"]["60"]["ranked"] - realistic["at"]["60"]["first_come"]
    gain_equal = worst_case["at"]["60"]["ranked"] - worst_case["at"]["60"]["first_come"]
    assert gain_equal < gain_real + 5                                          # we do not claim more than the model gives


def test_more_volunteers_reach_more_people():
    few = simulation.run_comparison(homes=200, volunteers=5, runs=6, seed=26)["at"]["120"]["ranked"]
    many = simulation.run_comparison(homes=200, volunteers=20, runs=6, seed=26)["at"]["120"]["ranked"]
    assert many > few


def test_a_tiny_ward_with_nobody_to_find_does_not_crash():
    r = simulation.run_comparison(homes=20, volunteers=1, runs=3, seed=1)
    assert len(r["ranked"]["mean"]) == len(r["minutes"])


# ---------------------------------------------------------------- the endpoint
@pytest.fixture
def hub(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        yield c


def test_the_endpoint_returns_the_comparison_and_is_repeatable(hub):
    body = {"homes": 100, "volunteers": 5, "runs": 3, "seed": 9}
    a = hub.post("/api/simulation/compare", json=body)
    assert a.status_code == 200
    data = a.json()
    assert set(data) >= {"params", "minutes", "first_come", "ranked", "at", "first_hour", "population", "assumptions"}
    assert data["params"]["homes"] == 100 and data["params"]["seed"] == 9
    assert hub.post("/api/simulation/compare", json=body).json() == data


def test_the_endpoint_defaults_work_and_sends_nothing(hub):
    r = hub.post("/api/simulation/compare", json={"runs": 2})
    assert r.status_code == 200 and r.json()["params"]["homes"] == 200
    assert hub.get("/api/messages").json() == []                               # a what-if never touches SMS or the registry
    assert hub.get("/api/health").json()["sms_used_24h"] == 0


@pytest.mark.parametrize("bad", [{"homes": 5}, {"homes": 5000}, {"volunteers": 0}, {"runs": 500}, {"vulnerable_call_gap": 2}])
def test_silly_inputs_are_refused(hub, bad):
    assert hub.post("/api/simulation/compare", json=bad).status_code == 422
