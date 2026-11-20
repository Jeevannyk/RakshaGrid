# RakshaGrid: No one left silent

**Mentor round 1** · Code for INNOVEX '26 · Track PS5 Abhedya (Disaster Resilience) · Team Indrath (INX26-00335)
Team: Ravi Shashi Netre, Jeevan Nayak, Samiksha S Shetty

---

## 1. The problem in one paragraph

In a flood, help goes to whoever calls first, not to whoever needs it most. The people most at risk (the bedridden, the elderly, people with disabilities, families with infants) are often the ones who *cannot* call, so in a first-come queue they are invisible. Requests also scatter across calls and WhatsApp groups with no order and no addresses, and mobile data is the first thing to fail.

**RakshaGrid is a ward-level flood response hub.** It warns residents, hears back by SMS, ranks everyone by need with the reason shown, treats **silence** as a signal, and sends the nearest NSS volunteer to the top of the list.

## 2. Who it is for

| Who | Where they fit | How they use it |
|---|---|---|
| **Residents** (the people we protect) | Low-lying wards along the Netravati and Gurupura rivers; elderly, bedridden, disabled, infants' families | Get a flood alert by **SMS** on any basic phone. Reply **1 = safe, 2 = help, 3 = water at home**. They may be unable to reply at all, and the system is built for that case. |
| **Buddies** | A neighbour or relative registered in advance for a vulnerable resident | Told at once when the resident asks for help or goes silent. Informal, never a dependency. |
| **NSS volunteers** | Trained student volunteers | Receive a task by SMS (who, address, landmark, reason) and reply **DONE** when finished. |
| **Coordinator** | Ward officer or NSS lead running the response | Laptop dashboard: map, ranked queue, ward risk, message log. Confirms every Critical alert and approves dispatch. |

We do **not** replace 112 or official warnings. We add triage, proactive outreach, silence detection and volunteer coordination on top, and the ranked list can be handed to the district control room and rescue forces.

## 3. How it works

1. **Warn:** the risk engine watches rain, river level, terrain and residents' WATER reports. When a ward turns Critical, the coordinator confirms and an SMS alert goes out. (A human approves every Critical alert, to avoid false alarms.)
2. **Hear back:** residents reply by SMS at any time, prompted or not.
3. **Rank:** `score = vulnerability × ward risk × time silent × reply factor`, and every row shows *why* (for example "bedridden · Critical · silent 2 h"). Ranking does not need the resident's reply, so a bedridden person is already high on the list before anyone texts.
4. **Silence is a signal:** one silent home triggers a welfare check. If most of a ward is silent, the hub flags **WARD UNREACHABLE** instead of dozens of separate alarms, and the coordinator prints a visit list.
5. **Dispatch:** the buddy is alerted at once, and the nearest available volunteer (straight-line distance from a registered base) gets the task. The volunteer replies **DONE**, the task closes and the queue reorders.

**Safety rule built in:** the system escalates automatically but only a human can de-escalate. An unverified message can never remove someone from the list.

## 4. Architecture

```mermaid
flowchart LR
  subgraph PEOPLE["PEOPLE"]
    R["Resident<br/>any basic phone"]
    B["Buddy<br/>neighbour"]
    V["NSS volunteer<br/>phone"]
    C["Coordinator<br/>laptop dashboard"]
  end

  subgraph LINK["CONNECTIVITY - no internet needed"]
    CELL["Cell network<br/>SMS"]
    GW["Gateway phone<br/>Android + SIM"]
  end

  subgraph HUB["RAKSHAGRID HUB - laptop, runs fully offline"]
    API["FastAPI server"]
    SMS["SMS layer<br/>send / receive / delivery reports<br/>daily cap"]
    PARSE["Parser<br/>1 2 3, SAFE HELP WATER"]
    RISK["Risk engine<br/>rain, river, terrain, WATER"]
    CONF["Coordinator confirm"]
    RANK["Ranker<br/>explainable score"]
    SIL["Silence and outage rule"]
    DISP["Dispatcher<br/>buddy, nearest volunteer, DONE"]
    DB[("SQLite<br/>registry, messages, tasks, audit")]
    UI["Dashboard<br/>offline India map"]
  end

  R -- SMS --> CELL
  V -- SMS --> CELL
  B -- SMS --> CELL
  CELL <--> GW
  GW <-- "USB cable (adb tunnels)" --> API
  API --- SMS
  SMS --> PARSE --> RANK
  RISK --> CONF --> SMS
  RANK --> DISP --> SMS
  SIL --> RANK
  API --- DB
  API --- UI
  C --- UI

  classDef built fill:#d6f0dc,stroke:#1e8e3e,color:#10351a;
  classDef planned fill:#eceff3,stroke:#8a93a3,color:#3b4252,stroke-dasharray: 4 3;
  class API,SMS,DB,UI built;
  class PARSE,RISK,CONF,RANK,SIL,DISP planned;
```

*Green = built and working in Phase 1. Grey dashed = planned for Phases 2 to 4.*

<details>
<summary>Plain-text version of the same diagram</summary>

```
 PEOPLE                  CONNECTIVITY                  RAKSHAGRID HUB (laptop, offline)
 ------                  ------------                  --------------------------------
 Resident (any phone) -SMS-+
 Buddy ---------------SMS--+--> Cell network <--> Gateway phone <--USB--> FastAPI server
 NSS volunteer -------SMS--+     (SMS only)       (Android + SIM)         |
                                                                          +-- SMS layer (send / receive / receipts / daily cap)
 Coordinator -- dashboard on the laptop ------------------------------->  +-- Parser -> Ranker -> Dispatcher
                                                                          +-- Risk engine -> Coordinator confirm
                                                                          +-- Silence + outage rule
                                                                          +-- SQLite  +  offline India map
```
</details>

**Four ways information reaches the hub:** cellular SMS (the wide-area link, needs towers but not internet), the laptop dashboard, local web pages for buddy and volunteer, and **silence** itself (no check-in in a danger zone triggers a welfare visit).

## 5. What we use

| Part | Choice | Why |
|---|---|---|
| Backend | **Python FastAPI** + **SQLite** | Submitted in our idea deck; nothing to install at the venue; the whole database is one file |
| SMS link | An **Android phone with a SIM** running an open-source SMS gateway app, connected to the laptop by **USB (adb tunnels)** | Real SMS with no internet and no Wi-Fi; the laptop is genuinely offline |
| Map | **MapLibre GL** drawing a **full-India offline vector map** (OpenStreetMap data via Protomaps, zoom 0 to 15, about 5 GB) | Works with no internet; street-level detail and labels |
| Pages | Plain **HTML / CSS / JavaScript**, libraries bundled locally | No app to install; no CDN links, so nothing breaks offline |
| Distance | Haversine (straight line) from a volunteer's registered base | Simple and explainable; live GPS and road routing are future work |
| Tests | pytest with a **mocked gateway phone** | Real SMS is limited (about 100 a day), so tests never send one |

## 6. Where we are (end of Phase 1)

| Area | Status |
|---|---|
| Repo and project structure | Done |
| Hub backend (FastAPI + SQLite schema for wards, households, volunteers, messages, tasks, audit) | Done |
| SMS layer: send, receive, delivery reports, switchable real/simulated backend, one-click fallback | Done, tested against a mocked gateway |
| Daily SMS safety cap (counts real SMS parts in a rolling 24 h; refuses to send past the limit) | Done |
| Demo registry: 3 wards, 36 households, 5 volunteers (synthetic people; 2 are mapped to real team phones) | Done |
| Offline India map and dashboard (status strip, map, message log, send box) | Done |
| **First real SMS round trip** (hub to gateway phone to a real phone, and the reply back) | **Being tested now** |
| Parser, ranker with reasons, simulator panel | Next (Phase 2) |
| Dispatcher, buddy, volunteer DONE loop | Phase 3 |
| Risk engine, coordinator confirm, silence and outage rule | Phase 4 |

## 7. The demo (5 minutes) and what is real

Hero case: **Lakshmi amma, 82, bedridden, stays silent.** Ward 7 turns Critical, the coordinator confirms, her phone gets the alert and she does not reply. The queue ranks her first with the reason shown, the buddy is told, a volunteer's phone buzzes with the task, and the volunteer replies **DONE**. Finally the simulator silences the whole ward and the dashboard flips to **WARD UNREACHABLE**.

| Real | Simulated |
|---|---|
| Gateway phone sending and receiving actual SMS | About 35 other households on the map |
| One resident phone (Lakshmi) and one volunteer phone | Their replies and silence (simulator buttons) |
| All logic: parsing, ranking, silence, outage, dispatch | Other volunteers' positions, rain and river readings, and time (compressed) |
| Dashboard and offline map | The buddy (a browser window on the laptop) |

We say openly that the demo uses real phones with simulated homes.

## 8. Limitations we state ourselves

1. **No cell tower means no SMS.** We detect it (the ward is flagged unreachable and a printable visit list goes to volunteers) but we do not claim to communicate without towers. That needs radio, LoRa or satellite, and it is our next step.
2. "Nearest volunteer" is straight-line distance from a registered base, not live GPS or road-aware.
3. The flood ETA is a heuristic, not a forecast, and is labelled that way.
4. Silence is ambiguous (a dead phone or deep sleep), which is why the buddy check and the coordinator's confirmation come before dispatch.
5. A consumer SIM as the SMS gateway is a demo stand-in. Production would use an authorised sender route or cell broadcast.
6. Resident data is sensitive. The design is consent-based registration, minimum fields, stored only on the hub, deleted after the event.

## 9. Compliance and credits

- **All project code in this repository was written during the event.**
- **Prepared before kickoff (data and a one-off check, not project code):** the offline map data file (OpenStreetMap data from a Protomaps build) and a throwaway smoke test that confirmed the SMS gateway app works over USB. The throwaway test code is not in this repository.
- **Open-source components:** MapLibre GL JS (BSD-3), pmtiles.js, the Protomaps `basemaps` style library, Noto Sans fonts (OFL), and the Android "SMS Gateway" app. Map data © OpenStreetMap contributors (ODbL), basemap by Protomaps. Borders follow OpenStreetMap, not the Survey of India.
- Demo people are synthetic and coordinates are approximate. No real resident data is used. Real phone numbers and passwords stay in a git-ignored local config file.

## 10. What we would like from mentors

1. Is using an open-source SMS gateway app acceptable under the "no pre-made code" rule? We have listed it in the credits.
2. Will a monitor or projector, and table power for three phones, be available at the evaluation?
3. Is a demo with real phones for two actors plus about 35 simulated households convincing enough for Execution, or should we add more?
4. Feedback on the ranking weights and on how best to explain the "silence is a signal" idea in 5 minutes.
