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


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """CREATE TABLE IF NOT EXISTS never changes a table that already exists, so a database made by an
    older version of the hub would miss columns added later. Add them here, keeping every row."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
    if "segments" not in columns:
        conn.execute("ALTER TABLE messages ADD COLUMN segments INTEGER NOT NULL DEFAULT 1")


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
