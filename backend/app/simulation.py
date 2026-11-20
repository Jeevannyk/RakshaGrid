"""A what-if simulation: a first-come queue versus RakshaGrid's ranking, on a synthetic Critical ward.

It answers one question with numbers: when volunteers are scarce, how quickly are the most vulnerable homes reached?

How it is fair:
 - Both strategies get the SAME population, the same call and reply times, and the same travel and visit times.
 - RakshaGrid's side uses the hub's REAL scoring function (ranker.score_household) with the real weights, so the
   ranking here is the ranking the dashboard shows. Replies and silence update it as time passes.
 - It also counts the cost: visits to homes that did not need help (wasted visits).
 - Vulnerable people are modelled as LESS able to call or text. A switch makes everyone equally able, which is the
   honest worst case for RakshaGrid.

It is a model on a synthetic ward with stated assumptions. It is not a field result, and every screen says so.
"""
import heapq
import random
from datetime import datetime, timedelta, timezone

from .ranker.ranker import score_household
from .ranker.weights import DEFAULTS

HORIZON_MIN = 180
STEP_MIN = 5
MINUTES = list(range(0, HORIZON_MIN + 1, STEP_MIN))
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
HIGH_V = 4                                   # need value at which a household counts as high-vulnerability

# Share of households by their (single) vulnerability flag. Roughly the demo registry's mix.
FLAG_SHARES = {None: 0.43, "chronic_illness": 0.12, "elderly_alone": 0.18, "sensory_impaired": 0.03, "disabled": 0.06,
               "infant": 0.05, "pregnant": 0.02, "dementia": 0.02, "bedridden": 0.07, "oxygen_dependent": 0.02}
# Chance that a household that needs help is able to call or text for it.
REACH = {None: 0.90, "chronic_illness": 0.85, "infant": 0.80, "pregnant": 0.80, "elderly_alone": 0.50,
         "disabled": 0.50, "sensory_impaired": 0.40, "bedridden": 0.30, "oxygen_dependent": 0.30, "dementia": 0.20}
HEALTHY_REACH = REACH[None]
NEED_CHANCE = {"high": 0.9, "mid": 0.5, "low": 0.3}
MEAN_CALL_MIN, MEAN_REPLY_MIN = 25.0, 10.0

ASSUMPTIONS = [
    "One synthetic ward in Critical, with every home alerted at minute 0.",
    "A home needs help with probability 90% if it is high-vulnerability (bedridden, oxygen-dependent, disabled, infant, "
    "pregnant, dementia), 50% if elderly alone or sensory impaired, 30% otherwise.",
    "A home that needs help can call or text with probability 90% if it has no flag. Vulnerable people are less able "
    "(bedridden and oxygen-dependent 30%, dementia 20%, disabled and elderly alone 50%) unless you choose 'everyone calls equally'.",
    "First-come: volunteers visit only people who called, in the order they called. RakshaGrid: volunteers visit by the "
    "hub's real ranking, and replies and silence update it as time passes. RakshaGrid knows who is vulnerable from the "
    "registry; a call queue does not.",
    "Conservative for first-come: nobody makes a false-alarm call, so first-come never wastes a visit. RakshaGrid's "
    "wasted visits (to homes that did not need help) are counted.",
    "A visit is 8 to 20 minutes of travel plus 10 to 20 minutes on site. The draws are the same for both strategies.",
    "Each figure is the average of the runs. The shaded band is the 10th to 90th percentile across runs.",
    "This is a model on a synthetic ward with stated assumptions, not a field result.",
]


def _need_value(flag):
    table = DEFAULTS["vulnerability"]
    return table[flag] if flag else table["other"]


def _reach(flag, gap):
    """Ability to call or text. gap 1 = realistic (vulnerable people less able), gap 0 = everyone as able as a healthy person."""
    return HEALTHY_REACH - gap * (HEALTHY_REACH - REACH[flag])


def _population(rng, n, gap):
    flags = rng.choices(list(FLAG_SHARES), weights=list(FLAG_SHARES.values()), k=n)
    homes = []
    for i, flag in enumerate(flags):
        v = _need_value(flag)
        tier = "high" if v >= HIGH_V else "mid" if v == 3 else "low"
        needs = rng.random() < NEED_CHANCE[tier]
        reach = _reach(flag, gap)
        calls = needs and rng.random() < reach                       # first-come only ever hears from people who call
        responds = rng.random() < reach                              # RakshaGrid hears from anyone able to text
        homes.append({
            "id": i, "flag": flag, "flags": [flag] if flag else [], "v": v, "high": v >= HIGH_V, "needs": needs,
            "call_t": rng.expovariate(1 / MEAN_CALL_MIN) if calls else None,
            "reply_t": rng.expovariate(1 / MEAN_REPLY_MIN) if responds else None,
            "travel": rng.uniform(8, 20), "service": rng.uniform(10, 20),
        })
    return homes


def _run_first_come(homes, volunteers):
    callers = sorted((h for h in homes if h["call_t"] is not None), key=lambda h: h["call_t"])
    visited, arrivals = set(), {}
    heap = [(0.0, v) for v in range(volunteers)]
    heapq.heapify(heap)
    while heap:
        t, vid = heapq.heappop(heap)
        if t > HORIZON_MIN:
            break
        pick = next((h for h in callers if h["id"] not in visited and h["call_t"] <= t), None)
        if pick is None:                                               # nobody has called yet: wait for the next call
            upcoming = [h["call_t"] for h in callers if h["id"] not in visited and h["call_t"] > t]
            if upcoming:
                heapq.heappush(heap, (min(upcoming), vid))
            continue
        visited.add(pick["id"])
        arrive = t + pick["travel"]
        arrivals[pick["id"]] = arrive
        heapq.heappush(heap, (arrive + pick["service"], vid))
    return arrivals


def _run_ranked(homes, volunteers):
    weights = DEFAULTS
    delivered = START.isoformat()
    reply_iso = {h["id"]: (START + timedelta(minutes=h["reply_t"])).isoformat() for h in homes if h["reply_t"] is not None}
    visited, arrivals = set(), {}
    heap = [(0.0, v) for v in range(volunteers)]
    heapq.heapify(heap)
    while heap:
        t, vid = heapq.heappop(heap)
        if t > HORIZON_MIN:
            break
        now = START + timedelta(minutes=t)
        best, best_key = None, None
        for h in homes:
            if h["id"] in visited:
                continue
            replied = h["reply_t"] is not None and h["reply_t"] <= t
            reply = ("HELP" if h["needs"] else "SAFE") if replied else None
            row = {"vulnerability_flags": h["flags"], "status": "ALERTED", "last_delivered_at": delivered,
                   "last_reply_type": reply, "last_reply_at": reply_iso.get(h["id"]) if replied else None,
                   "water_level": None, "buddy_verdict": None}
            s = score_household(row, "CRITICAL", now, weights)          # the dashboard's own scoring
            key = (s["score"], s["factors"]["V"], s["silent_hours"], -h["id"])
            if best_key is None or key > best_key:
                best, best_key = h, key
        if best is None:
            continue                                                    # everyone has been visited
        visited.add(best["id"])
        arrive = t + best["travel"]
        arrivals[best["id"]] = arrive
        heapq.heappush(heap, (arrive + best["service"], vid))
    return arrivals


def _curve(arrivals, targets):
    if not targets:
        return [0.0] * len(MINUTES)
    return [100.0 * sum(1 for i in targets if i in arrivals and arrivals[i] <= m) / len(targets) for m in MINUTES]


def _first_hour(arrivals, by_id):
    seen = [i for i, a in arrivals.items() if a <= 60]
    return {"visits": len(seen), "wasted": sum(1 for i in seen if not by_id[i]["needs"]),
            "to_high_need": sum(1 for i in seen if by_id[i]["high"] and by_id[i]["needs"])}


def _band(runs):
    """Mean and the 10th to 90th percentile across runs, at every minute."""
    mean, low, high = [], [], []
    for column in zip(*runs):
        ordered = sorted(column)
        mean.append(round(sum(column) / len(column), 1))
        low.append(round(ordered[int(0.1 * (len(ordered) - 1))], 1))
        high.append(round(ordered[int(0.9 * (len(ordered) - 1))], 1))
    return {"mean": mean, "low": low, "high": high}


def run_comparison(homes: int = 200, volunteers: int = 10, runs: int = 20, vulnerable_call_gap: float = 1.0, seed: int | None = 26) -> dict:
    seed = 26 if seed is None else seed
    curves = {"first_come": [], "ranked": []}
    hour = {"first_come": [], "ranked": []}
    targets_total = 0
    for r in range(runs):
        rng = random.Random(seed * 1000 + r)
        population = _population(rng, homes, vulnerable_call_gap)
        by_id = {h["id"]: h for h in population}
        targets = [h["id"] for h in population if h["high"] and h["needs"]]
        targets_total += len(targets)
        for name, arrivals in (("first_come", _run_first_come(population, volunteers)), ("ranked", _run_ranked(population, volunteers))):
            curves[name].append(_curve(arrivals, targets))
            hour[name].append(_first_hour(arrivals, by_id))

    def avg(name, key):
        return round(sum(x[key] for x in hour[name]) / runs, 1)

    bands = {name: _band(rows) for name, rows in curves.items()}
    at = {str(m): {name: bands[name]["mean"][MINUTES.index(m)] for name in bands} for m in (60, 120, 180)}
    return {
        "params": {"homes": homes, "volunteers": volunteers, "runs": runs, "vulnerable_call_gap": vulnerable_call_gap, "seed": seed},
        "minutes": MINUTES, "first_come": bands["first_come"], "ranked": bands["ranked"], "at": at,
        "first_hour": {name: {"visits": avg(name, "visits"), "wasted": avg(name, "wasted"), "to_high_need": avg(name, "to_high_need")}
                       for name in bands},
        "population": {"households": homes, "high_vulnerability_needing_help": round(targets_total / runs, 1)},
        "assumptions": ASSUMPTIONS,
    }
