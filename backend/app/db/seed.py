"""Loads the demo registry (wards, households, volunteers) from data/seed/*.json.

Seed files hold fake people only. Real phone numbers come from config/local.json
(`real_phones`): a seeded person marked "real_slot" becomes a real, non-simulated actor
only when a number is configured for them.
"""
import json
import secrets
import sqlite3

from ..config import Settings
from ..phones import digits, to_e164
from .database import get_config, now_iso, set_config


def _read(settings: Settings, name: str) -> list[dict]:
    return json.loads((settings.seed_dir / f"{name}.json").read_text(encoding="utf-8"))


def _phone(settings: Settings, person: dict) -> tuple[str, int]:
    """(phone, is_simulated) for a seeded household/volunteer."""
    real = settings.real_phones.get(person["id"])
    # A placeholder like "+91XXXXXXXXXX" has too few digits, so it never counts as a real number.
    if person.get("real_slot") and real and len(digits(real)) >= 10:
        return to_e164(real, settings.default_country_code), 0
    return person.get("phone", ""), 1


def sync_real_phones(conn: sqlite3.Connection, settings: Settings) -> None:
    """Apply config/local.json `real_phones` to the registry on every start.

    The database is only seeded once, so without this a changed number (swapped phone or SIM)
    would be ignored. A real-slot person with no configured number goes back to simulated.
    """
    for table in ("households", "volunteers"):
        for person in _read(settings, table):
            if not person.get("real_slot"):
                continue
            phone, simulated = _phone(settings, person)
            conn.execute(f"UPDATE {table} SET phone = ?, is_simulated = ? WHERE id = ?",
                         (phone, simulated, person["id"]))
    conn.commit()


def sync_seed_vulnerabilities(conn: sqlite3.Connection, settings: Settings) -> None:
    """Apply each seeded household's vulnerability flags and age on every start.

    The database is only seeded once, so without this a database created earlier would never see
    vulnerability types added to data/seed/households.json later. The seed file is the source of truth
    for these two fields in the demo registry.
    """
    for h in _read(settings, "households"):
        conn.execute("UPDATE households SET vulnerability_flags = ?, age = ? WHERE id = ?",
                     (json.dumps(h.get("vulnerability_flags", [])), h.get("age"), h["id"]))
    conn.commit()


def seed_if_empty(conn: sqlite3.Connection, settings: Settings) -> bool:
    """Returns True when it loaded data, False when the registry already existed."""
    if conn.execute("SELECT COUNT(*) FROM wards").fetchone()[0]:
        return False

    for w in _read(settings, "wards"):
        conn.execute(
            "INSERT INTO wards(id, name, past_flood_level_m, low_lying, center_lat, center_lon) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (w["id"], w["name"], w["past_flood_level_m"], int(w.get("low_lying", True)),
             w["center_lat"], w["center_lon"]),
        )

    consent = now_iso()
    for h in _read(settings, "households"):
        phone, simulated = _phone(settings, h)
        conn.execute(
            "INSERT INTO households(id, ward_id, name, age, address_text, landmark, lat, lon, phone, "
            "caregiver_phone, language, vulnerability_flags, buddy_name, buddy_phone, consent_at, "
            "is_simulated, token) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (h["id"], h["ward_id"], h["name"], h.get("age"), h.get("address_text"), h.get("landmark"),
             h["lat"], h["lon"], phone, h.get("caregiver_phone"), h.get("language", "English"),
             json.dumps(h.get("vulnerability_flags", [])), h.get("buddy_name"), h.get("buddy_phone"),
             consent, simulated, secrets.token_urlsafe(6)),
        )

    for v in _read(settings, "volunteers"):
        phone, simulated = _phone(settings, v)
        conn.execute(
            "INSERT INTO volunteers(id, name, phone, base_lat, base_lon, available, is_simulated, token) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (v["id"], v["name"], phone, v["base_lat"], v["base_lon"], 1, simulated, secrets.token_urlsafe(6)),
        )

    if get_config(conn, "sms_backend") is None:
        set_config(conn, "sms_backend", settings.sms_backend)
    conn.commit()
    return True
