"""The separate web addresses for the coordinator and volunteer apps. No SMS code runs here."""
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def hub(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "t.db"))) as c:
        yield c


def volunteer_token(hub, ident="V-02"):
    return next(v["token"] for v in hub.get("/api/volunteers").json() if v["id"] == ident)


def test_home_goes_to_the_coordinator_address(hub):
    r = hub.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/coordinator"


def test_coordinator_has_its_own_address(hub):
    r = hub.get("/coordinator")
    assert r.status_code == 200 and "RakshaGrid - Coordinator" in r.text and "coordinator.js" in r.text


def test_volunteer_has_its_own_address_and_the_short_link_still_works(hub):
    tok = volunteer_token(hub)
    for path in (f"/volunteer/{tok}", f"/v/{tok}"):
        r = hub.get(path)
        assert r.status_code == 200 and "RakshaGrid - Volunteer" in r.text and "volunteer.js" in r.text


def test_the_volunteer_page_does_not_load_the_coordinator_code(hub):
    r = hub.get(f"/volunteer/{volunteer_token(hub)}")
    assert "coordinator.js" not in r.text and "maplibre" not in r.text      # a phone does not need the map
