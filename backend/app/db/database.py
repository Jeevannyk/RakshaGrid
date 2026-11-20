"""SQLite access. One short-lived connection per request keeps threads out of each other's way."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path | str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: FastAPI may open and close a request's connection on different worker threads.
    conn = sqlite3.connect(db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    _add_missing_columns(conn)
    conn.commit()


# Columns added after the first release: table -> [(column, definition)].
ADDED_COLUMNS = {
    "messages": [("segments", "INTEGER NOT NULL DEFAULT 1"), ("purpose", "TEXT")],
    "wards": [("alerted_at", "TEXT"), ("manual", "INTEGER NOT NULL DEFAULT 0")],
    "households": [("last_reply_type", "TEXT"), ("last_reply_note", "TEXT"),
                   ("water_level", "INTEGER"), ("buddy_verdict", "TEXT"),
                   ("reping_count", "INTEGER NOT NULL DEFAULT 0")],
    "tasks": [("distance_km", "REAL"), ("notice_message_id", "INTEGER"), ("accepted_ts", "TEXT"),
              ("auto", "INTEGER NOT NULL DEFAULT 0"), ("accept_due_real", "REAL")],
    "auto_pending": [("created_real", "REAL")],
}


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """CREATE TABLE IF NOT EXISTS never changes a table that already exists, so a database made by an
    older version of the hub would miss columns added later. Add them here, keeping every row."""
    for table, columns in ADDED_COLUMNS.items():
        have = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, definition in columns:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def get_config(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_config(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO config(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def audit(conn: sqlite3.Connection, actor: str, action: str, details: dict | str | None = None) -> None:
    if isinstance(details, dict):
        details = json.dumps(details, ensure_ascii=False)
    conn.execute(
        "INSERT INTO audit(ts, actor, action, details) VALUES(?, ?, ?, ?)",
        (now_iso(), actor, action, details),
    )
    conn.commit()
