"""Builds the live ranked queue from the database."""
import json
import sqlite3

from ..clock import hub_now
from .ranker import rank, score_household
from .weights import load_weights

LISTED_STATES_EXCLUDED = ("CLOSED",)       # a household a person has closed no longer needs a visit


def build_queue(conn: sqlite3.Connection) -> list[dict]:
    weights = load_weights(conn)
    now = hub_now(conn)
    wards = {w["id"]: dict(w) for w in conn.execute("SELECT * FROM wards")}
    rows = []
    for r in conn.execute("SELECT * FROM households"):
        h = dict(r)
        if h["status"] in LISTED_STATES_EXCLUDED:
            continue
        h["vulnerability_flags"] = json.loads(h["vulnerability_flags"])
        ward = wards[h["ward_id"]]
        scored = score_household(h, ward["risk_state"], now, weights)
        rows.append({
            "id": h["id"], "name": h["name"], "age": h["age"], "ward_id": h["ward_id"],
            "ward_name": ward["name"], "ward_state": ward["risk_state"],
            "status": h["status"], "flags": h["vulnerability_flags"],
            "address": h["address_text"], "landmark": h["landmark"], "phone": h["phone"],
            "buddy_name": h["buddy_name"], "lat": h["lat"], "lon": h["lon"],
            "is_simulated": bool(h["is_simulated"]), "buddy_verdict": h["buddy_verdict"],
            "token": h["token"], "alerted": bool(h["last_alert_at"]), "delivered": bool(h["last_delivered_at"]),
            **scored,
        })
    return rank(rows)
