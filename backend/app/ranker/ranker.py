"""The ranking: score = V x R x T x reply factor, with a plain-English reason on every row.

Pure functions (no database), so the scoring can be read and tested on its own.
Safety rule: the score never *needs* a reply, and nothing here removes anyone from the list.
Escalation is automatic; only a person can take a household off the list.
"""
from datetime import datetime

WATER_WORDS = {1: "ankle-deep", 2: "knee-deep", 3: "waist-deep or more"}


def _hours(since_iso: str | None, now: datetime) -> float:
    if not since_iso:
        return 0.0
    return max(0.0, (now - datetime.fromisoformat(since_iso)).total_seconds() / 3600)


def top_flag(flags: list[str], weights: dict) -> tuple[str | None, int]:
    """(flag name, V) of the most serious vulnerability flag, or (None, the 'other' value)."""
    table = weights["vulnerability"]
    known = [f for f in flags if f in table]
    if not known:
        return None, table["other"]
    best = max(known, key=lambda f: table[f])
    return best, table[best]


def age_bonus(age: int | None, weights: dict) -> float:
    rule = weights["age"]
    if not age or age <= rule["from_age"]:
        return 0.0
    return min(rule["cap"], rule["per_year"] * (age - rule["from_age"]))


def vulnerability(flags: list[str], weights: dict, age: int | None = None) -> tuple[str | None, float, list[str]]:
    """(top flag, V, the other known flags). V is the top flag's value, plus a small capped bonus for each
    other flag (its own value x per_point), plus a smaller capped bonus for age. So a bedridden person who
    also lives alone scores above one who is only bedridden, and the older of two otherwise identical people
    scores above the younger, without either ever overtaking the next tier up (flags < 0.9, age < 0.1)."""
    top, v = top_flag(flags, weights)
    table = weights["vulnerability"]
    others = [f for f in dict.fromkeys(flags) if f in table and f != top] if top else []
    rule = weights["compound"]
    bonus = min(rule["cap"], rule["per_point"] * sum(table[f] for f in others))
    return top, round(v + bonus + age_bonus(age, weights), 3), others


def silent_hours(h: dict, now: datetime, weights: dict) -> float:
    """How long the household has gone without a sign of life since the alert reached it.

    Starts at delivery, not at send, and keeps counting while a volunteer is sent or sent back: being
    handed on does not make a silent person any less silent. A SAFE reply resets the clock; HELP and
    WATER mean the person is in contact, so they are not 'silent'. A household that was never alerted
    has no delivery time, so it is not silent either.
    """
    reply = h.get("last_reply_type")
    if reply is None:
        return _hours(h.get("last_delivered_at"), now)
    if reply == "SAFE":
        since_reply = _hours(h.get("last_reply_at"), now)
        return since_reply if since_reply >= weights["safe_recheck_hours"] else 0.0
    return 0.0


def reply_factor(h: dict, weights: dict, now: datetime) -> tuple[float, str | None]:
    """(multiplier, reason text) from the resident's reply and the buddy's verdict."""
    table = weights["reply"]
    reply = h.get("last_reply_type")
    verdict = h.get("buddy_verdict")
    factor, text = 1.0, None

    if reply == "HELP":
        factor, text = table["HELP"], "HELP"
    elif reply == "WATER":
        level = h.get("water_level")
        factor, text = table["WATER"], "water at home" + (f" ({WATER_WORDS[level]})" if level in WATER_WORDS else "")
    elif reply == "SAFE":
        if _hours(h.get("last_reply_at"), now) < weights["safe_recheck_hours"]:
            factor, text = table["SAFE"], "replied safe"
        else:
            text = "safe reply is old, re-check due"

    # The buddy can raise the score. A buddy's 'checked safe' only lowers it when the resident has not
    # asked for help: an explicit HELP is never undone by someone else.
    if verdict == "NEED_VOLUNTEER":
        factor *= table["NEED_VOLUNTEER"]
        text = (text + " + " if text else "") + "buddy: needs volunteer"
    elif verdict == "CHECKED_SAFE" and reply not in ("HELP", "WATER"):
        factor *= table["CHECKED_SAFE"]
        text = (text + " + " if text else "") + "buddy: checked safe"
    return factor, text


def _duration(hours: float) -> str:
    if hours < 1:
        return f"{round(hours * 60)} min"
    return f"{hours:.1f}".rstrip("0").rstrip(".") + " h"


def score_household(h: dict, ward_state: str, now: datetime, weights: dict) -> dict:
    flag, v, others = vulnerability(h["vulnerability_flags"], weights, h.get("age"))
    r =weights["risk"].get(ward_state, weights["risk"]["NORMAL"])
    silent = silent_hours(h, now, weights)
    s = weights["silence"]
    t = 1 + s["per_hour"] * min(silent, s["cap_hours"])
    factor, reply_text = reply_factor(h, weights, now)

    dispatched = h.get("status") == "DISPATCHED"
    parts = []
    if dispatched:
        parts.append("volunteer sent")
    if reply_text:
        parts.append(reply_text)
    if flag:
        parts.append(" + ".join(f.replace("_", " ") for f in [flag, *others]))
    if ward_state != "NORMAL":
        parts.append(ward_state.capitalize())
    if silent >= 1 / 12:                                # five minutes or more
        parts.append(f"silent {_duration(silent)}")

    return {
        "score": round(v * r * t * factor, 2),
        "reason": " · ".join(parts) if parts else "registered household",
        "factors": {"V": v, "R": r, "T": round(t, 2), "reply": round(factor, 2)},
        "silent_hours": round(silent, 2),
        "dispatched": dispatched,
    }


def rank(rows: list[dict]) -> list[dict]:
    """Sort scored rows. Households a volunteer is already on the way to go below everyone still waiting.
    Otherwise higher score first; ties go to the more vulnerable, then the longer silence, then the id."""
    ordered = sorted(rows, key=lambda x: (x.get("dispatched", False), -x["score"], -x["factors"]["V"],
                                          -x["silent_hours"], x["id"]))
    for i, row in enumerate(ordered, start=1):
        row["rank"] = i
    return ordered
