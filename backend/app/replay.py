"""A scripted flood replay for the demo: a few hours of river and rain readings, plus a burst of WATER reports,
played back in about a minute.

It is driven by polling (see silence.tick), not by a thread. Readings are stamped with HUB time, one real second
of replay stands for (scenario minutes / duration) scenario minutes. Nothing in a replay sends an SMS: the WATER
reports come from virtual handsets through the same code a real SMS would use.
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

from .config import Settings
from . import clock
from .db.database import audit, get_config, set_config
from .risk import engine
from .sms import service

KEY = "replay"


class ReplayError(Exception):
    pass


def available(settings: Settings) -> list[str]:
    return sorted(p.stem for p in settings.scenario_dir.glob("*.json"))


def _load(settings: Settings, name: str) -> dict:
    path = settings.scenario_dir / f"{name}.json"
    if not path.exists() or path.parent != settings.scenario_dir:
        raise ReplayError(f"no scenario called {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def _real_now() -> datetime:
    return datetime.now(timezone.utc)


def start(conn: sqlite3.Connection, settings: Settings, name: str = "flood_replay", duration_s: float = 60) -> dict:
    scenario = _load(settings, name)
    wards = sorted({s["ward_id"] for s in scenario["steps"]})
    marks = ",".join("?" * len(wards))
    conn.execute(f"DELETE FROM readings WHERE source = 'replay' AND ward_id IN ({marks})", wards)
    conn.execute(f"UPDATE wards SET manual = 0, risk_state = 'NORMAL', alerted_at = NULL WHERE id IN ({marks})", wards)
    # Playing it again starts clean: forget the WATER reports a previous run produced, or the ward would turn Critical at once.
    homes = sorted({e["household_id"] for e in scenario.get("events", [])})
    if homes:
        hm = ",".join("?" * len(homes))
        conn.execute(f"DELETE FROM water_reports WHERE household_id IN ({hm})", homes)
        conn.execute(f"UPDATE households SET last_reply_type = NULL, last_reply_at = NULL, last_reply_note = NULL, water_level = NULL, "
                     f"status = CASE WHEN status IN ('REPLIED_HELP', 'REPLIED_SAFE') THEN 'UNALERTED' ELSE status END "
                     f"WHERE id IN ({hm}) AND last_reply_type = 'WATER'", homes)
    conn.commit()
    state = {"name": name, "started": _real_now().isoformat(), "hub_start": clock.hub_now_iso(conn), "duration_s": float(duration_s),
             "total_min": scenario["total_min"], "next_step": 0, "next_event": 0, "finished": False}
    set_config(conn, KEY, json.dumps(state))
    audit(conn, "coordinator", "replay_start", {"scenario": name, "duration_s": duration_s})
    from . import autoassign                    # imported here: autoassign pulls in the dispatcher
    autoassign.new_episode(conn)                # a new flood: the assigner's panel starts empty
    return status(conn, settings)


def stop(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM config WHERE key = ?", (KEY,))
    conn.commit()


def status(conn: sqlite3.Connection, settings: Settings | None = None) -> dict:
    raw = get_config(conn, KEY)
    if not raw:
        return {"running": False, "finished": False, "progress": 0.0, "scenario_min": 0}
    state = json.loads(raw)
    elapsed = (_real_now() - datetime.fromisoformat(state["started"])).total_seconds()
    progress = min(1.0, elapsed / state["duration_s"])
    return {"running": not state["finished"], "finished": state["finished"], "name": state["name"],
            "progress": round(progress, 3), "scenario_min": round(progress * state["total_min"])}


def advance(conn: sqlite3.Connection, settings: Settings) -> None:
    """Apply every reading and event whose time has come. Does nothing when no replay is running."""
    raw = get_config(conn, KEY)
    if not raw:
        return
    state = json.loads(raw)
    if state["finished"]:
        return
    scenario = _load(settings, state["name"])
    elapsed = (_real_now() - datetime.fromisoformat(state["started"])).total_seconds()
    at_min = min(1.0, elapsed / state["duration_s"]) * state["total_min"]

    steps, events = scenario["steps"], scenario.get("events", [])
    while state["next_step"] < len(steps) and steps[state["next_step"]]["at_min"] <= at_min:
        s = steps[state["next_step"]]
        # Stamp the reading with its SCENARIO time (start + its minute), so the river's rate of rise is the story's.
        story_time = (datetime.fromisoformat(state["hub_start"]) + timedelta(minutes=s["at_min"])).isoformat(timespec="seconds")
        engine.add_reading(conn, s["ward_id"], s.get("rain_mm_h"), s.get("river_level_m"), source="replay", ts=story_time)
        state["next_step"] += 1
    while state["next_event"] < len(events) and events[state["next_event"]]["at_min"] <= at_min:
        e = events[state["next_event"]]
        home = conn.execute("SELECT phone FROM households WHERE id = ?", (e["household_id"],)).fetchone()
        if home:                                              # a virtual handset replies, through the real reply path
            service.handle_incoming(conn, home["phone"], e["text"], channel="sim", backend="simulator")
        state["next_event"] += 1
    state["finished"] = at_min >= state["total_min"] and state["next_step"] >= len(steps) and state["next_event"] >= len(events)
    set_config(conn, KEY, json.dumps(state))
