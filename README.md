# RakshaGrid

### Not Me, But You. No one left silent.

*Team Indrath* · Code for INNOVEX '26 · Team ID INX26-00335 · Track PS5 *Abhedya: Disaster Resilience*
Ravi Shashi Netre · Jeevan Nayak · Samiksha S Shetty

RakshaGrid is an *offline-first, ward-level flood response hub. It runs on a single laptop, talks to people over **plain SMS* through an Android gateway phone, and needs *no internet. It warns residents, hears back, **ranks every household by need and shows the reason, treats **silence as a signal*, and sends the nearest volunteer to the top of the list.

![RakshaGrid architecture](docs/architecture-diagram.png)

---

## Contents

1. [The problem](#1-the-problem)
2. [What RakshaGrid does](#2-what-rakshagrid-does)
3. [How it works, end to end](#3-how-it-works-end-to-end)
4. [Architecture and devices](#4-architecture-and-devices)
5. [Features in detail](#5-features-in-detail)
6. [Why these design choices](#6-why-these-design-choices)
7. [Safety guarantees](#7-safety-guarantees)
8. [Real and simulated: what the demo is made of](#8-real-and-simulated-what-the-demo-is-made-of)
9. [Does the ranking help? The simulation](#9-does-the-ranking-help-the-simulation)
10. [Tech stack](#10-tech-stack)
11. [Getting started](#11-getting-started)
12. [Repository layout](#12-repository-layout)
13. [API and database overview](#13-api-and-database-overview)
14. [Testing and QA](#14-testing-and-qa)
15. [Honest limits](#15-honest-limits)
16. [Next steps](#16-next-steps)
17. [Credits and licences](#17-credits-and-licences)

---

## 1. The problem

When floods hit coastal Karnataka, *help goes to whoever calls first, not to whoever needs it most.*

- *Mobile data fails first.* Alerts are one-way and district-wide. Help requests scatter across phone calls and WhatsApp groups, with no order and no addresses.
- *The most at-risk people are often the ones who cannot ask.* A bedridden 82-year-old with a keypad phone never presses SOS. In a first-come queue, she is invisible.
- *Real example, Kerala 2018:* WhatsApp and social media were vital, and volunteers set up district groups. But thousands of volunteers had to sort requests by hand into spreadsheets, with duplicates and rumours mixed in. Reported accounts: [The Caravan](https://caravanmagazine.in/vantage/how-social-media-was-vital-to-rescue-efforts-during-the-kerala-floods), [The News Minute](https://www.thenewsminute.com/kerala/relief-logistics-mental-health-lessons-learnt-kerala-floods-87282), [BOOM](https://www.boomlive.in/kerala-floods-fake-news-about-dam-burst-no-power-create-panic).

We do not claim that calls or WhatsApp failed. They saved lives. What none of them gives a ward coordinator is *a ranked, registry-based list, and a way to notice who stayed silent.* RakshaGrid sits on top of those channels. It does not replace 112 or official warnings.

*Who faces it:* families in low-lying wards along the Netravati and Gurupura rivers, every monsoon. Hit hardest: the elderly, the bedridden, people with disabilities, pregnant women, people with dementia, people on oxygen, and families with infants.

---

## 2. What RakshaGrid does

| Step | What happens |
|---|---|
| *Warn* | A risk engine reads river and rain readings and residents' "water at home" reports, and marks each ward Normal, Watch or Critical. *A person confirms* before any flood alert SMS is sent. |
| *Hear back* | Residents answer by SMS from any basic phone: 1 safe, 2 help, 3 water. Kannada words work too. |
| *Rank* | Every household gets a score: *need × ward risk × time silent × reply*. Every rank shows its reason, for example bedridden + elderly alone · Critical · silent 2 h. |
| *Dispatch* | The nearest free NSS volunteer gets a task by SMS (name, age, address, landmark) and closes it by replying DONE. In a Critical ward the hub assigns volunteers automatically; a person can always override. |

### Four ideas that make it different

1. *Silence is a signal.* A home that doesn't answer moves up the list, not out of sight. If most of a ward goes quiet, the hub raises one "ward unreachable" flag and a printable visit list.
2. *Need, not arrival time.* The registry already knows who is bedridden or on oxygen, so *replies are optional*: a reply is a bonus, and with no reply the formula still ranks the home.
3. *Works with no internet.* A laptop, one gateway phone and plain SMS. The map is an offline file.
4. *A person decides.* The hub never sends a flood alert by itself. Only a person can take a household off the list.

---

## 3. How it works, end to end

The case we follow throughout: *Ward 7 (Jeppu / Bolar, on the Netravati bank), **Lakshmi Amma* (82, bedridden, living alone) and *Rohan D'Souza* (an NSS volunteer).

1. *Before the monsoon, NSS volunteers register households at the door, with consent: name, age, address, landmark, phone, language and vulnerability flags. That is the **registry*. (In this repository it is loaded from data/seed/.)
2. *The river rises.* Readings (typed in, or played back from a recorded flood) move Ward 7 from Normal to Watch to Critical, with an estimated time to its past flood level. The hub only makes a *Confirm and send alert* button appear.
3. *Automatic assignment starts.* In a Critical ward, the hub sends the nearest free simulated volunteers to the highest-ranked vulnerable homes, one by one, after a 10-second countdown (*Send now* and *Stop* are on screen).
4. *A person confirms the alert* after seeing its cost. Lakshmi's phone gets: FLOOD ALERT Ward 7. Reply 1=SAFE 2=HELP 3=WATER at home.
5. *She replies 2.* The hub reads it as HELP, her rank jumps, and the Messages page logs exactly how it was understood.
6. *The coordinator dispatches Rohan*, the nearest volunteer (about 0.5 km). He gets one SMS under 160 characters, visits, and replies DONE. The task closes and Lakshmi leaves the active list.
7. *Time passes.* Homes that never replied are marked silent after 60 minutes (30 for the most fragile). No alarm goes off: they simply *rise* in the ranking. If most of the ward is silent, one *WARD UNREACHABLE* flag appears with a *printable ranked visit list* that works with every phone dead.

---

## 4. Architecture and devices


                      (browser on the laptop)
   Coordinator  <-->  http://127.0.0.1:8000/coordinator      React pages, no build step, no CDN
                                |
                                |  JSON over HTTP (the page polls every 1-5 s)
                                v
   +------------------ THE HUB (FastAPI + SQLite, one process) -------------------+
   |  parser   ranker   risk engine   alerting   silence/tick   dispatcher         |
   |  auto-assign   replay   simulation   SMS layer   self-check   audit log        |
   |                       SQLite database (data/rakshagrid.db)                     |
   +--------------------------------|----------------------------------------------+
                                    |  SMS layer picks a backend per recipient
              +---------------------+----------------------+
              | simulator (virtual handsets)       gateway (real SMS)
              | 35 homes, 4 volunteers             adb USB tunnels, no Wi-Fi
              v                                              v
        nothing leaves the laptop                   Phone A (gateway app, "SMS Gateway for Android")
                                                          |  sends/receives real SMS over the SIM
                                                    +-----+------+
                                                    v            v
                                              Phone B          Phone C
                                        Lakshmi Amma (H-014)  Rohan D'Souza (V-02)
                                        the real household    the real volunteer


*Roles:* the *resident* (any basic phone, SMS only), the *NSS volunteer* (task and DONE by SMS), and the *coordinator* (a ward officer or NSS lead at the laptop, who approves every important step).

*Devices:* the *laptop* runs the hub and dashboard, fully offline. *Phone A* is the gateway: an Android phone with a SIM running the open-source SMS Gateway for Android app in Local Server mode, joined to the laptop by USB. It is the hub's only way to send and receive real SMS. *Phones B and C* stand in for one real household and one real volunteer.

*How the laptop talks to Phone A with no network:* two adb tunnels over USB (see scripts/usb_tunnels.bat):

- adb forward tcp:18080 tcp:8080: the hub calls the gateway app at 127.0.0.1:18080.
- adb reverse tcp:9876 tcp:8000: the gateway app calls 127.0.0.1:9876 on the phone, which reaches the hub's /webhook/gateway, to deliver replies and delivery reports.

---

## 5. Features in detail

### 5.1 The registry

36 households across 3 wards (Ward 7 Jeppu / Bolar, Ward 12 Ullal / Kotepura, Ward 18 Kulur / Gurupura bank) and 5 volunteers. Each household has a name, age, address, landmark, GPS position, phone, language (Kannada or English) and one or more vulnerability flags: elderly alone, chronic illness, bedridden, disabled, infant, pregnant, sensory impaired, dementia, oxygen dependent.

### 5.2 SMS in and out, and how a reply is understood

- *Routing rule:* a real SMS goes out only if the hub's global backend is gateway *and* the recipient is one of the real phones. Everyone else is a virtual handset that uses the same code path and sends nothing.
- *Segments:* messages are counted in SMS parts (160/153 characters ASCII, 70/67 Unicode). A hard *daily cap* counts parts over a rolling 24 hours.
- *Delivery states* move forward only: queued, sent, delivered or failed. A delivery report from the phone starts a home's silence clock; until then a home reads "Alert not delivered", never "silent".
- *Reply parser* (the first word decides; the vocabulary depends on who is writing):

| Sender | They write | Meaning |
|---|---|---|
| Resident | 1, safe, ಸುರಕ್ಷಿತ | SAFE |
| Resident | 2, help, ಸಹಾಯ (extra words kept as a note) | HELP |
| Resident | 3, water, ನೀರು, 3 2 | WATER (with a level: 1 ankle, 2 knee, 3 waist or more) |
| Volunteer | yes, ok, accept, omw | ACCEPT (an automatic task) |
| Volunteer | done, visited, completed, finished | DONE |
| Volunteer | cant, can't, unable, busy | CANT |

Safeguards: "not done" is never read as DONE; ambiguous text like ok cant is ignored rather than guessed; a word from the wrong role (a resident saying yes) means nothing; garbled, hostile or oversized text is stored as plain data and cannot do anything. Unknown numbers are logged and change nothing. Phone numbers are matched on their last 10 digits, and more than 3 real SMS per 10 minutes from one number is rate-limited.

### 5.3 The ranking: who to help first


score = V × R × T × reply


| Part | Meaning | Values |
|---|---|---|
| *V*, vulnerability | Top flag, plus a small capped bonus for other flags and for age | bedridden / oxygen 5; disabled / infant / pregnant / dementia 4; elderly alone / sensory 3; chronic 2; none 1 |
| *R*, ward risk | The ward's state | Normal 1, Watch 2, Critical 4 |
| *T, silence | 1 + 0.5 × hours silent (capped at 6 h, so 1.0 to 4.0). The clock starts when the alert is **delivered* | 1.0 to 4.0 |
| *reply* | What they said | none ×1, HELP ×1.5, WATER ×1.25, SAFE ×0.3 (a SAFE older than 3 h is treated as unchecked) |

- *Extra-flag bonus:* 0.1 × the sum of the other flags' values, capped at 0.9, so extra flags order people inside a tier but never lift them over the next tier. *Age bonus:* 0.003 per year over 60, capped at 0.09.
- *Ordering:* households a volunteer is already visiting go last; then higher score; then higher V; then longer silence; then ID. A household closed by a person leaves the queue.
- *Every card shows its reason*, built from the parts that apply, and the detail panel shows the four factors, so a coordinator can challenge any ranking.
- *Worked examples* (these use the default weights):

| Situation | Calculation | Score |
|---|---|---|
| Lakshmi Amma (bedridden + elderly alone, 82), ward Normal, nothing yet | 5.366 × 1 × 1 × 1 | *5.37* |
| Same, ward Critical, silent 2 h | 5.366 × 4 × 2.0 × 1 | *42.9* |
| Bedridden only, Critical, silent 6 h or more | 5 × 4 × 4.0 × 1 | *80* |
| Same, replied 2 (help) | 5 × 4 × 1.0 × 1.5 | *30* |
| Same, replied 1 (safe) | 5 × 4 × 1.0 × 0.3 | *6* |

All numbers are *starting values to calibrate with NSS and ASHA workers, not proven ones.* They live in the database and can be changed live (GET/PUT /api/ranking/weights); a bad value is refused instead of breaking the ranking.

### 5.4 The risk engine

A rule-based heuristic that suggests a state for each ward. Inputs: river and rain readings from the last 6 hours and residents' WATER reports from the last 3 hours.

- *Critical* if the river's estimated time to the ward's past flood level is *3 hours or less, or the river is at **90% or more* of that level, or *3 or more different homes* report water.
- *Watch* if that time is *6 hours or less, or rain is **20 mm/h or more*.
- The estimate is a straight-line projection of how fast the river has been rising. *It is an estimate, not a forecast*, and every screen says so.
- A person can pin a ward's state by hand; the engine then leaves it alone until it is handed back. The engine *never sends anything*.

### 5.5 The alert (a person confirms)

Only for a Critical ward, only by a person's click, *once per Critical period. Before it sends, a pop-up shows the exact text, how many households, how many **real* SMS it costs, today's usage against the cap, and a warning if it would go over. Simulated homes get a virtual alert and no SMS. A *re-ping* is a deliberate second click that reaches only homes that have not answered.

### 5.6 Silence, ward unreachable, and a hub that can't send

- A home that was alerted, delivered and has not replied is marked *silent* after *60 minutes, or **30 minutes* for the most fragile (bedridden, disabled, oxygen dependent).
- If *60% or more* of a ward's alerted homes are silent (and at least 5 were alerted), the hub raises *one WARD UNREACHABLE flag* instead of dozens of alarms, with a link to the *printable visit list*: ranked, with address, landmark, phone and a tick box. It comes from the registry alone, so it works with every phone dead.
- *A broken hub is never mistaken for a silent ward.* The hub checks itself: if the gateway is unreachable, or the last 3 real SMS all failed, it shows a red *HUB CAN'T SEND* banner and flags no ward unreachable while it shows.
- Silence is not a verdict (it could be a dead battery or someone asleep), so it raises a *visit*, not an alarm.

### 5.7 Dispatch and automatic assignment

- *By hand:* the household panel lists volunteers nearest first (straight-line distance, so a coordinator can override if a road is flooded). *Dispatch nearest* creates a task, sends one SMS of at most 160 ASCII characters, and marks the home DISPATCHED. One open task per volunteer and per household; ten rapid clicks still make one task. DONE closes the task and the home; CANT hands the home to the next volunteer. *Reassign, **Resend SMS, **Mark done* and *Mark safe (verified)* are always available.
- *Automatic (on by default):* when a ward is Critical, the hub walks the ranked queue and gives each vulnerable home needing help the *nearest free simulated volunteer* (priority-first greedy matching), at most *3 automatic tasks* at a time. Each assignment shows a *10-second countdown, then goes out one at a time, 4 seconds apart. The volunteer replies YES to accept (simulated volunteers do it by themselves). If a volunteer says CANT, or does not answer within **5 minutes, the same home goes to the next nearest volunteer, and an unresponsive volunteer is skipped for 15 minutes. **Send now, **Stop* and *Turn on* are on the Volunteer tasks page.
- *Real phones are never automatic.* Lakshmi Amma and Rohan are always matched by hand, so automation can never spend a real SMS.

### 5.8 The hub clock and the heartbeat

Silence is measured in hours, but a demo lasts minutes, so the hub has its own clock (×1, ×30, ×120, plus jump-forward buttons). Everything that measures silence, replies, task age and timeouts is stamped with hub time, so the ranking stays consistent however the clock is set. There is *no background thread: every time the dashboard asks for the queue, the hub runs one *tick (advance the flood replay, move un-pinned wards, mark overdue homes silent, judge ward unreachable, run automatic assignment). Automation therefore runs only while a dashboard is open.

### 5.9 The pages

| Page | Address | What it is |
|---|---|---|
| *Coordinator* | /coordinator | *Dashboard* (ward tiles, the ranked "Who to help first" list, household detail with "why this rank", the offline map), *Volunteer tasks* (the auto-assign panel and task cards), *Messages* (the SMS log with how each was read), *Simulation, **Controls* |
| *Volunteer page* | /volunteer/<token> | A phone-sized page for one volunteer: the task, a call button, *Done* and *I can't go* |
| *Visit list* | /visit-list/<ward id> | The printable ranked list for volunteers on foot |

Status is always shown as a *word plus a shape plus a colour*, never colour alone. Text from people or from SMS is always rendered as plain text, so a hostile message cannot run anything.

### 5.10 The flood replay

*Controls → Flood replay → Start* plays a scripted six-hour flood in about a minute (river readings for Wards 7 and 12, and three Ward 7 homes texting that they have water), so a demo shows Normal, Watch, Critical without waiting for a monsoon. It is demo data, not a record of a real flood, and it sends no SMS.

---

## 6. Why these design choices

Each choice below rests on a reported case. Figures differ between sources, so they are described as reported; open the link before quoting a number.

| Choice | Why | Evidence |
|---|---|---|
| *SMS, not calls* | Voice is the first thing carriers throttle in a big disaster; calling every home does not scale; a missed call is ambiguous; a helpline cannot tell who is bedridden | In the 2011 Tohoku earthquake, voice traffic was restricted by up to 90% while SMS and packet traffic generally kept flowing ([Japan MIC](https://www.soumu.go.jp/johotsusintokei/whitepaper/eng/WP2011/part1.pdf)). FEMA advises text over calls in emergencies ([FEMA](https://www.fema.gov/blog/use-text-messaging-get-information-during-and-after-disaster)). During Hurricane Harvey, 911 was reported overwhelmed ([HuffPost](https://www.huffpost.com/entry/citizen-rescues-floods-harvey_n_59a341d0e4b05710aa5d1aeb)) |
| *Not automated voice calls* | Needs internet (against offline-first), costs per call, is one-way, and still needs towers | A GovTech report describes an evacuation where automated calls to at least 20,000 homes failed ([GovTech](https://www.govtech.com/em/disaster/Do-Alert-Notifications-Fail-Expectations.html)). One incident; we don't generalise |
| *Not WhatsApp / Telegram groups* | They need a smartphone and data, and groups have no registry, no order and no silence detection | Kerala 2018 (above). India still has an estimated 250 to 400 million feature-phone users ([Business Today](https://www.businesstoday.in/amp/technology/news/story/feature-phones-still-king-in-india-but-smartphones-catching-up-fast-reveals-cmr-study-425746-2024-04-16)) |
| *Rank by vulnerability* | Deaths concentrate among the elderly and the frail | In Louisiana after Hurricane Katrina, 49% of victims were aged 75 or older ([PubMed](https://pubmed.ncbi.nlm.nih.gov/18756175/)) |
| *Detect an outage and print a visit list* | Towers do fail in Indian floods | In the 2015 Chennai floods, waterlogging cut power to mobile towers and restoration took days ([The News Minute](https://www.thenewsminute.com/article/why-chennai-facing-poor-mobile-phone-signal-issues-36550)). We state the limit: no tower means no SMS |
| *A human confirms every alert* | Rumours and false alarms spread fast in disasters | Kerala 2018: a false dam-burst claim and fake helpline numbers circulated ([BOOM](https://www.boomlive.in/kerala-floods-fake-news-about-dam-burst-no-power-create-panic)) |
| *Greedy automatic matching* | Explainable and predictable: the most urgent home always gets the best volunteer available to it. A global optimum could save travel but would sometimes make an urgent home wait | Design choice |

---

## 7. Safety guarantees

What the code enforces, and what the tests check:

1. *The flood alert is never automatic.* Only a person's click sends it, only for a Critical ward, once per Critical period.
2. *Every real SMS shows its cost first, and a hard daily cap stops overspending. **Practice mode* sends nothing.
3. *Real phones are never assigned automatically*, so automation can never spend a real SMS.
4. *Only a person can take a household off the list.* An unverified text never does. A SAFE reply only lowers priority.
5. *A silent home is never "not delivered", and **a broken hub is never an "unreachable ward"*.
6. *Hostile or garbled text cannot do anything:* it is stored as data, shown as plain text and parsed conservatively (tested with HTML, SQL, emoji, null bytes, 20 KB bodies and malformed JSON).
7. *A bad ranking weight cannot break the ranking*, and a double-click cannot create two tasks.
8. *Nothing is lost on a restart:* wards, replies, tasks, messages and settings persist in SQLite.
9. *The hub listens on localhost only*, and gateway credentials never leave config/local.json or any response.
10. *Every consequential action is audited* (alerts, dispatches, state changes, setting changes, timeouts).

---

## 8. Real and simulated: what the demo is made of

| Real | Simulated |
|---|---|
| The gateway phone sending and receiving real SMS | The other 35 households |
| Phone B (Lakshmi Amma) and Phone C (Rohan) | Their replies and silence, played through the same code path |
| All the logic: ranking, risk engine, silence, dispatch, automatic assignment, parser, timers | The other 4 volunteers (they accept automatically) |
| The dashboard and the offline map | River and rain readings, and the clock speed |

A simulated person "replies" through the exact function a real SMS goes through, so behaviour is identical. Only the people are simulated, not the logic.

---

## 9. Does the ranking help? The simulation

*Simulation* (a page in the coordinator app) answers one question: when volunteers are scarce, how quickly are the most vulnerable homes reached?

It compares a *first-come queue* with RakshaGrid's *ranking* on one synthetic ward.

- Both strategies get the *same population, the same call and reply times, and the same travel and visit times.*
- RakshaGrid's side calls the hub's *real scoring function* with the real weights.
- It counts the cost: visits to homes that did not need help.
- Vulnerable people are modelled as *less able to call or text*. A switch makes everyone equally able, which is the honest worst case for RakshaGrid.
- It is conservative for first-come: nobody makes a false-alarm call, so first-come wastes no visit.

*Results with the defaults* (200 homes, 10 volunteers, 20 runs, seed 26), share of high-vulnerability homes that need help reached within:

| Within | First-come | RakshaGrid |
|---|---|---|
| 1 hour | about 15% | about 43% |
| 2 hours | about 32% | about 89% |
| 3 hours | about 47% | about 95% |

Cost: about 1.6 wasted visits in the first hour (first-come: 0). With *Everyone calls equally*, the gap shrinks (about 22% vs 46% at one hour) but ranking still reaches more.

> *This is a model on a synthetic ward with stated assumptions (listed on the page). It is not a field result.* Calibrating it with real data is a next step.

---

## 10. Tech stack

| Layer | What we use | Why |
|---|---|---|
| Backend | Python 3.11, *FastAPI*, Uvicorn, Pydantic, httpx | Fast to build; nothing to install at the venue |
| Database | *SQLite* (one file, WAL mode) | No server; easy to back up to a USB stick |
| Front end | *React 18* with htm templates and plain CSS, served from the same laptop | No build step and no CDN, so it works offline |
| Map | *MapLibre GL JS* + *PMTiles* + Protomaps basemap style | Street-level vector map read from one local file |
| Map data | *OpenStreetMap* via Protomaps, all of India, zoom 0 to 15 (about 5 GB, not in the repository) | Street-level detail with no internet |
| SMS | An Android phone with a SIM running the open-source *SMS Gateway for Android* app (Local Server mode) | Real SMS through the cell network, no internet |
| Laptop to phone | *USB cable* with adb port forwarding, and webhooks for replies | The laptop stays genuinely offline |
| Distance | Haversine (straight line) from a volunteer's base | Simple and explainable |
| Parsing | A small rule-based parser: 1/2/3, SAFE/HELP/WATER, Kannada keywords | No AI, fully predictable |
| Testing | *pytest* with a fake gateway phone, plus headless render checks | Real SMS is limited and costs money |
| Hardware | One laptop, one Android phone, one USB cable | About what a ward office already has |

---

## 11. Getting started

### Prerequisites

- Python 3.11 or newer.
- For *real SMS* (optional): an Android phone with a SIM and the SMS Gateway for Android app, a USB cable, and adb on the laptop.
- For the *offline map* (optional): an OpenStreetMap / Protomaps extract of your region as data/maps/india.pmtiles. Without it, everything works and the map area shows a note that the file is missing.

### Install and run (Practice mode: nothing real is sent)

bash
pip install -r backend/requirements.txt
cp config/config.example.json config/local.json     # then edit it (see below)
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000


On Windows, scripts\run_hub.bat does the last step and opens the browser. Then open *http://127.0.0.1:8000/coordinator. For a first look, set "sms_backend": "simulator" in config/local.json, then use **Controls → Flood replay → Start*.

### Configuration (config/local.json, git-ignored)

| Key | Meaning |
|---|---|
| sms_backend | gateway (real SMS to the two real phones) or simulator (nothing real). Applied at every start |
| sms_daily_limit | Hard cap on real SMS parts per rolling 24 hours |
| broadcast_message | The one fixed text for the "Send to real phones" button |
| gateway_url, gateway_username, gateway_password | From the gateway app's Home tab |
| gateway_signing_key | Optional: if set, webhook events must be signed with it |
| webhook_url | Where the gateway app calls the hub |
| real_phones | {"H-014": "+91…", "V-02": "+91…"}: only these two become real recipients |

*Never commit config/local.json.* It holds the gateway password and real phone numbers.

### Real SMS through the gateway phone

1. On the phone: install the gateway app, start it in *Local Server* mode, turn on USB debugging, and *turn off RCS / Chat features* in Google Messages (otherwise a reply can arrive as a chat and the hub never sees it).
2. On the laptop: run scripts\usb_tunnels.bat (or adb forward tcp:18080 tcp:8080 and adb reverse tcp:9876 tcp:8000).
3. Register the webhook once: POST http://127.0.0.1:8000/api/gateway/register-webhook.
4. In the dashboard: *Controls → SMS mode → Real SMS* (it asks first and shows today's usage).

A full end-to-end test with the two real phones costs *2 real SMS* (the alert and the task). Replies from the phones cost the gateway nothing.

### Run the tests

bash
cd backend
python -m pytest -q


The tests *cannot send a real SMS*: a safety net makes any attempt to reach the real gateway an error.

---

## 12. Repository layout

| Path | What is in it |
|---|---|
| backend/app/ | The hub: parser/, ranker/, risk/, dispatcher/, sms/, silence.py, alerting.py, autoassign.py, replies.py, replay.py, simulation.py, clock.py, selfcheck.py, db/, api/ |
| backend/tests/ | The automated tests |
| data/seed/ | wards.json, households.json, volunteers.json: the registry loaded on first start |
| data/scenarios/flood_replay.json | The scripted flood for the demo |
| data/maps/ | Where india.pmtiles lives (not in git; too large) |
| web/app/ | The coordinator, volunteer and visit-list pages |
| web/vendor/ | React, htm, MapLibre, PMTiles, basemap styles, the Inter font and map glyphs, all local |
| web/dashboard/, web/volunteer/ | Earlier first-phase pages, no longer used by the current app |
| web/buddy/, web/shared/ | The neighbour notification page (early feature) and a shared stylesheet |
| config/ | config.example.json (committed); local.json (your secrets, git-ignored) |
| scripts/ | run_hub.bat, usb_tunnels.bat |
| docs/ | The architecture diagram, mentor-round write-up and screenshots |

---

## 13. API and database overview

Everything the pages do is a call to the hub's HTTP API (about 50 operations). Start the hub and open */docs* for the interactive list. The main groups:

| Area | Examples |
|---|---|
| Status | GET /api/health (backend, gateway reachability, SMS used today, hub-can't-send) |
| Registry | GET /api/wards, /api/households, /api/volunteers |
| Queue and ranking | GET /api/queue (also the heartbeat), GET/PUT /api/ranking/weights |
| Risk | POST /api/readings, GET /api/wards/{id}/risk, POST /api/wards/{id}/state and /auto |
| Alert | GET /api/wards/{id}/alert-preview, POST /api/wards/{id}/alert and /reping |
| Dispatch | GET /api/dispatch/candidates, POST /api/dispatch, GET /api/tasks, POST /api/tasks/{id}/reassign and /done |
| Automatic assignment | GET/PUT /api/autoassign, POST /api/autoassign/send-now |
| SMS and gateway | POST /api/sms/send, GET /api/messages, POST /webhook/gateway |
| Simulator and replay | POST /api/sim/replay/start, POST /api/sim/reply, POST /api/sim/clock, POST /api/sim/reset |
| Simulation | POST /api/simulation/compare |

Validation is strict: an unknown ward or task is 404; a bad value is 422; a conflict (already alerted, busy volunteer) is 409.

*Database:* one SQLite file, data/rakshagrid.db (git-ignored). Main tables: wards, households, volunteers, readings, water_reports, messages, tasks, auto_pending, audit, config, gateway_log, webhook_events. New columns are added automatically to an older file, so updating never loses data.

---

## 14. Testing and QA

- *334 automated tests* (pytest), all passing, covering the parser, the ranker (every part of the formula and the tie-breaks), the risk engine, silence and unreachable logic, the SMS layer (segments, the cap, delivery states, the webhook and de-duplication), dispatch, automatic assignment (the cap, countdown, Send now, timeouts, real phones excluded, concurrency), the replay, the simulation, the database migration and the map endpoint.
- *A full live QA pass:* 190 checks against a running hub with a throwaway database (189 passed; the one miss was a wrong expectation in the check script, not a product bug): every endpoint, over 1,100 hostile requests, concurrency (48 simultaneous refreshes, 10 simultaneous dispatches) and restart persistence.
- *144 interface checks:* every page renders, hostile text in messages and names is escaped, and 300 tasks render.
- *Bugs that QA found and we fixed*, each with a regression test: (1) a wrong-typed ranking weight was saved and then crashed the queue; (2) ten simultaneous dispatch clicks created ten tasks; (3) the webhook returned a 500 for odd JSON shapes; (4) the risk endpoints reported the engine's suggestion instead of a pinned ward's real state.
- *Not covered by automation* (needs a manual run): real phones, real carrier delivery reports, RCS behaviour, the physical USB link and the offline map tiles.

---

## 15. Honest limits

We would rather say these ourselves than have them found.

- *The weights are starting values*, not validated against real data. They are tunable live.
- *The flood estimate is a straight-line projection*, not a forecast, and the risk engine is a heuristic.
- *Distances are straight-line*, not road distance. Flooded roads are not modelled, so the coordinator can override.
- *The simulation is a model* on a synthetic ward, not a field result.
- *Delivery receipts depend on the carrier.* "Delivered" means the text reached the handset, not that anyone read it.
- *Automation runs only while a dashboard is open* (there is no background thread).
- *Automatic matching is greedy*, not distance-optimal, and a volunteer chosen by distance can still be far away.
- *A silent home can be a dead battery or a sleeping person.* That is why silence raises a visit, not an alarm.
- *No tower means no SMS.* Reaching people in that case needs radio or LoRa; it is not built.
- *Kannada keywords* still need a native speaker's check.
- *The registry is loaded from a seed file.* Door-to-door registration is a process we describe; an in-app registration form is not built yet.
- *One hub, one laptop.* There is no login on the coordinator page (it is local), personal links are short (fine for a demo; lengthen them before any wider use), and the webhook is unsigned unless a signing key is configured.
- A neighbour ("buddy") notification page exists in the code, but it is an early feature. It is not part of the demonstrated flow, and we make no claims about it.
- *Only two phones are real.* Everyone else in the demo is simulated.

---

## 16. Next steps

- Calibrate the ranking weights with NSS and ASHA workers and real flood data.
- Add Kannada alerts checked by a native speaker.
- An in-app registration form for the pre-monsoon drive.
- Official rain and river feeds, and a way to link ward hubs.
- A radio / LoRa fallback for wards with no cell tower.
- The same engine for other hazards (landslide, cyclone): only the risk module changes.

---

## 17. Credits and licences

The application code in this repository was written by the team. It uses these open-source components, each under its own licence:

- *React* (MIT), *htm* (Apache-2.0), *MapLibre GL JS* (BSD-3-Clause), *PMTiles* and *Protomaps* basemaps, the *Inter* font (SIL Open Font Licence).
- *FastAPI, **Uvicorn, **httpx, **pytest* and *SQLite*.
- *SMS Gateway for Android*, the open-source app that runs on the gateway phone. It is a third-party component, not our code.
- Map data © *OpenStreetMap contributors* (ODbL), supplied through Protomaps. Borders follow OpenStreetMap, not the Survey of India.

Built for *Code for INNOVEX '26, NSS IT Wing, NMAMIT. Theme: *Navyug, A New Era. · Not Me, But You.
