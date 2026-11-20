from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def registry(client):
    hh = {h["id"]: h for h in client.get("/api/households").json()}
    vv = {v["id"]: v for v in client.get("/api/volunteers").json()}
    return hh["H-014"], vv["V-02"]


def start(db, real_phones):
    return TestClient(create_app(Settings(db_path=db, real_phones=real_phones)))


def test_changed_config_numbers_apply_on_next_start(tmp_path):
    db = tmp_path / "t.db"
    with start(db, {"H-014": "+919000000001", "V-02": "+919000000002"}) as c:
        lak, vol = registry(c)
        assert lak["phone"] == "+919000000001" and lak["is_simulated"] == 0
        assert vol["phone"] == "+919000000002" and vol["is_simulated"] == 0

    # a different phone is plugged in for the next run; the database already exists
    with start(db, {"H-014": "+919111111111", "V-02": "+919222222222"}) as c:
        lak, vol = registry(c)
        assert lak["phone"] == "+919111111111"
        assert vol["phone"] == "+919222222222"


def test_removing_a_number_makes_that_person_simulated_again(tmp_path):
    db = tmp_path / "t.db"
    with start(db, {"H-014": "+919000000001"}):
        pass
    with start(db, {}) as c:
        lak, _ = registry(c)
        assert lak["is_simulated"] == 1 and lak["phone"] == "+910000000014"


def test_only_the_two_demo_actors_can_ever_be_real(tmp_path):
    with start(tmp_path / "t.db", {"H-014": "+919000000001", "H-001": "+919333333333"}) as c:
        real = [h for h in c.get("/api/households").json() if not h["is_simulated"]]
        assert [h["id"] for h in real] == ["H-014"]
