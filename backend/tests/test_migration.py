"""A database made by an older hub version must keep working. No SMS code runs here."""
import sqlite3

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_old_database_without_segments_column_is_upgraded(tmp_path):
    db = tmp_path / "old.db"
    old = sqlite3.connect(db)
    old.executescript("""
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, direction TEXT NOT NULL,
            channel TEXT NOT NULL, backend TEXT NOT NULL, from_number TEXT, to_number TEXT,
            body TEXT NOT NULL, role TEXT, household_id TEXT, volunteer_id TEXT, parsed_type TEXT,
            delivery_status TEXT NOT NULL DEFAULT 'queued', sent_ts TEXT, delivered_ts TEXT,
            gw_id TEXT, sim_slot INTEGER, error TEXT);
        INSERT INTO messages(ts, direction, channel, backend, to_number, body, delivery_status)
        VALUES('2026-11-20T07:00:00+00:00', 'out', 'sms', 'gateway', '+910000000000', 'kept', 'sent');
    """)
    old.commit()
    old.close()

    with TestClient(create_app(Settings(db_path=db))) as c:
        rows = c.get("/api/messages").json()
        assert [r["body"] for r in rows] == ["kept"] and rows[0]["segments"] == 1
        assert c.get("/api/health").json()["sms_used_24h"] >= 0     # the call that crashed before
