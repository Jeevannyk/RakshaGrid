-- RakshaGrid hub schema. All times are UTC ISO-8601 strings.

CREATE TABLE IF NOT EXISTS wards (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    risk_state          TEXT NOT NULL DEFAULT 'NORMAL',     -- NORMAL | WATCH | CRITICAL
    unreachable         INTEGER NOT NULL DEFAULT 0,         -- ward outage flag
    past_flood_level_m  REAL,
    low_lying           INTEGER NOT NULL DEFAULT 1,
    center_lat          REAL,
    center_lon          REAL,
    thresholds          TEXT NOT NULL DEFAULT '{}',         -- JSON, per-ward overrides
    alerted_at          TEXT,                               -- when the coordinator confirmed the Critical alert (hub time)
    manual              INTEGER NOT NULL DEFAULT 0          -- 1 = a person set the state; the risk engine leaves it alone
);

CREATE TABLE IF NOT EXISTS households (
    id                    TEXT PRIMARY KEY,                 -- e.g. H-014
    ward_id               TEXT NOT NULL REFERENCES wards(id),
    name                  TEXT NOT NULL,
    age                   INTEGER,
    address_text          TEXT,
    landmark              TEXT,
    lat                   REAL,
    lon                   REAL,
    phone                 TEXT,
    caregiver_phone       TEXT,
    language              TEXT NOT NULL DEFAULT 'English',
    vulnerability_flags   TEXT NOT NULL DEFAULT '[]',       -- JSON list
    buddy_name            TEXT,
    buddy_phone           TEXT,
    consent_at            TEXT,
    status                TEXT NOT NULL DEFAULT 'UNALERTED',
    last_alert_at         TEXT,
    last_delivered_at     TEXT,
    last_reply_at         TEXT,
    last_reply_type       TEXT,                             -- SAFE | HELP | WATER (the resident's latest meaningful reply)
    last_reply_note       TEXT,                             -- free text after HELP
    water_level           INTEGER,                          -- 1 ankle, 2 knee, 3 waist or more
    buddy_verdict         TEXT,                             -- CHECKED_SAFE | NEED_VOLUNTEER
    reping_count          INTEGER NOT NULL DEFAULT 0,       -- how many times the alert was re-sent to this home
    is_simulated          INTEGER NOT NULL DEFAULT 1,
    token                 TEXT UNIQUE                       -- per-person page link
);

CREATE TABLE IF NOT EXISTS volunteers (
    id            TEXT PRIMARY KEY,                         -- e.g. V-02
    name          TEXT NOT NULL,
    phone         TEXT,
    base_lat      REAL,
    base_lon      REAL,
    available     INTEGER NOT NULL DEFAULT 1,
    is_simulated  INTEGER NOT NULL DEFAULT 1,
    token         TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS readings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    ward_id       TEXT REFERENCES wards(id),
    rain_mm_h     REAL,
    river_level_m REAL,
    source        TEXT NOT NULL                             -- manual | replay | feed
);

CREATE TABLE IF NOT EXISTS water_reports (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    household_id  TEXT NOT NULL REFERENCES households(id),
    level         INTEGER                                   -- 1 ankle, 2 knee, 3 waist+
);

CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT NOT NULL,
    direction       TEXT NOT NULL,                          -- in | out
    channel         TEXT NOT NULL,                          -- sms | sim | page
    backend         TEXT NOT NULL,                          -- gateway | simulator
    from_number     TEXT,
    to_number       TEXT,
    body            TEXT NOT NULL,
    role            TEXT,                                   -- resident | caregiver | buddy | volunteer | unknown | test
    household_id    TEXT REFERENCES households(id),
    volunteer_id    TEXT REFERENCES volunteers(id),
    parsed_type     TEXT,                                   -- filled by the parser (phase 2)
    delivery_status TEXT NOT NULL DEFAULT 'queued',         -- queued | sent | delivered | failed | received
    sent_ts         TEXT,
    delivered_ts    TEXT,
    gw_id           TEXT,                                   -- id the gateway app gave the message
    sim_slot        INTEGER,
    segments        INTEGER NOT NULL DEFAULT 1,             -- SMS parts billed (counts toward the daily cap)
    purpose         TEXT,                                   -- alert | task | NULL (a manual or test message)
    error           TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_gw ON messages(gw_id);
CREATE INDEX IF NOT EXISTS idx_messages_household ON messages(household_id);

CREATE TABLE IF NOT EXISTS tasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    household_id  TEXT NOT NULL REFERENCES households(id),
    volunteer_id  TEXT REFERENCES volunteers(id),
    created_ts    TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open',             -- open | done | cant | timeout | cancelled
    reason_text   TEXT,
    closed_ts     TEXT,
    distance_km   REAL,                                     -- volunteer's base to the household, straight line
    notice_message_id INTEGER,                              -- the task SMS (messages.id), for its delivery status
    accepted_ts   TEXT,                                     -- the volunteer's YES (hub time); NULL until they accept
    auto          INTEGER NOT NULL DEFAULT 0,               -- 1: assigned by the automatic assigner, not by a click
    accept_due_real REAL                                    -- simulated volunteers only: wall-clock second they will say YES
);

-- Assignments the automatic assigner has decided on and is about to make (a few seconds' notice, so it can be seen).
CREATE TABLE IF NOT EXISTS auto_pending (
    household_id  TEXT PRIMARY KEY REFERENCES households(id),
    volunteer_id  TEXT NOT NULL REFERENCES volunteers(id),
    distance_km   REAL,
    reason        TEXT,
    created_real  REAL,                                     -- wall-clock seconds, for the countdown bar
    due_real      REAL NOT NULL                             -- wall-clock seconds (not hub time): the countdown the coordinator sees
);

-- What a household's buddy is told, shown on the buddy's page (no SMS is ever sent to a buddy).
CREATE TABLE IF NOT EXISTS buddy_alerts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    household_id  TEXT NOT NULL REFERENCES households(id),
    kind          TEXT NOT NULL,                            -- HELP | DISPATCHED | CLOSED
    text          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_buddy_alerts_household ON buddy_alerts(household_id);

CREATE TABLE IF NOT EXISTS audit (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    actor    TEXT NOT NULL,
    action   TEXT NOT NULL,
    details  TEXT
);

CREATE TABLE IF NOT EXISTS config (
    key    TEXT PRIMARY KEY,
    value  TEXT
);

-- What the gateway phone sent the hub and what the hub did with it (newest 200 kept), for the Messages page.
CREATE TABLE IF NOT EXISTS gateway_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    event    TEXT NOT NULL,
    sender   TEXT,
    text     TEXT,
    outcome  TEXT NOT NULL
);

-- Gateway webhook envelope ids already handled (the app re-sends if it gets no 2xx in time).
CREATE TABLE IF NOT EXISTS webhook_events (
    id  TEXT PRIMARY KEY,
    ts  TEXT NOT NULL
);
