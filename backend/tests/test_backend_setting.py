"""The sms_backend line in local.json decides the mode at every start. No SMS code runs here."""
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import connect, get_config
from app.main import create_app


def saved_backend(db):
    conn = connect(db)
    try:
        return get_config(conn, "sms_backend")
    finally:
        conn.close()


def start(db, backend):
    return TestClient(create_app(Settings(db_path=db, sms_backend=backend)))


def test_config_line_wins_on_every_restart(tmp_path):
    db = tmp_path / "t.db"
    with start(db, "gateway"):
        assert saved_backend(db) == "gateway"
    with start(db, "simulator"):                       # one line changed in local.json, hub restarted
        assert saved_backend(db) == "simulator"
    with start(db, "gateway"):
        assert saved_backend(db) == "gateway"


def test_dashboard_button_lasts_only_until_restart(tmp_path):
    db = tmp_path / "t.db"
    with start(db, "gateway") as c:
        c.post("/api/config/backend", json={"backend": "simulator"})
        assert saved_backend(db) == "simulator"        # flipped live from the dashboard
    with start(db, "gateway"):
        assert saved_backend(db) == "gateway"          # the file's value is back after a restart
