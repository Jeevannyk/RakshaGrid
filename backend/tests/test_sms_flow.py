from conftest import REAL_RESIDENT, REAL_VOLUNTEER


def envelope(event, payload, env_id):
    return {"id": env_id, "event": event, "payload": payload}


def messages(client):
    return client.get("/api/messages").json()


def test_seed_registry_loaded(client):
    assert len(client.get("/api/wards").json()) == 3
    hh = client.get("/api/households").json()
    assert len(hh) == 36
    vols = client.get("/api/volunteers").json()
    assert len(vols) == 5
    lakshmi = next(h for h in hh if h["id"] == "H-014")
    assert lakshmi["phone"] == REAL_RESIDENT and lakshmi["is_simulated"] == 0
    assert "bedridden" in lakshmi["vulnerability_flags"]
    # everyone else stays virtual
    assert sum(1 for h in hh if not h["is_simulated"]) == 1
    assert next(v for v in vols if v["id"] == "V-02")["is_simulated"] == 0


def test_real_resident_goes_through_gateway(client, phone):
    msg = client.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "FLOOD ALERT Ward 7."}).json()
    assert msg["channel"] == "sms" and msg["backend"] == "gateway"
    assert msg["household_id"] == "H-014" and msg["role"] == "resident"
    assert msg["gw_id"] == "gw-1" and msg["delivery_status"] == "queued"
    assert len(phone.sent) == 1 and "+919876500014" in phone.sent[0]


def test_simulated_household_never_uses_the_phone(client, phone):
    msg = client.post("/api/sms/send", json={"to": "+910000000001", "text": "hello"}).json()
    assert msg["channel"] == "sim" and msg["backend"] == "simulator"
    assert msg["delivery_status"] == "delivered"
    assert phone.sent == []


def test_buddy_is_always_virtual(client, phone):
    # Lakshmi's buddy has a (fake) phone number but lives on a hub page, so no real SMS.
    msg = client.post("/api/sms/send", json={"to": "+910000010014", "text": "check on Lakshmi"}).json()
    assert msg["role"] == "buddy" and msg["household_id"] == "H-014"
    assert msg["channel"] == "sim" and phone.sent == []


def test_backend_toggle_falls_back_to_simulator(client, phone):
    client.post("/api/config/backend", json={"backend": "simulator"})
    msg = client.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "x"}).json()
    assert msg["channel"] == "sim" and phone.sent == []
    client.post("/api/config/backend", json={"backend": "gateway"})
    msg = client.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "y"}).json()
    assert msg["channel"] == "sms" and len(phone.sent) == 1


def test_gateway_down_is_recorded_not_crashed(client, phone):
    phone.fail = True
    msg = client.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "x"}).json()
    assert msg["delivery_status"] == "failed" and "503" in msg["error"]


def test_delivery_reports_move_forward_only(client):
    client.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "alert"})
    client.post("/webhook/gateway", json=envelope("sms:sent", {"messageId": "gw-1"}, "e1"))
    assert messages(client)[-1]["delivery_status"] == "sent"
    client.post("/webhook/gateway", json=envelope("sms:delivered", {"messageId": "gw-1"}, "e2"))
    last = messages(client)[-1]
    assert last["delivery_status"] == "delivered" and last["delivered_ts"]
    # a stale or contradictory report must not undo delivery
    client.post("/webhook/gateway", json=envelope("sms:sent", {"messageId": "gw-1"}, "e3"))
    client.post("/webhook/gateway", json=envelope("sms:failed", {"messageId": "gw-1", "reason": "x"}, "e4"))
    assert messages(client)[-1]["delivery_status"] == "delivered"


def test_report_arriving_before_send_returns_is_not_lost(client):
    # The phone can report "sent" before our own request has finished; the id is not known yet.
    client.post("/webhook/gateway", json=envelope("sms:delivered", {"messageId": "gw-1"}, "early"))
    client.post("/api/sms/send", json={"to": REAL_RESIDENT, "text": "alert"})
    assert messages(client)[-1]["delivery_status"] == "delivered"


def test_reply_from_real_resident_is_identified(client):
    res = client.post("/webhook/gateway", json=envelope(
        "sms:received", {"message": "2", "sender": "+919876500014"}, "r1")).json()
    assert res["result"] == "received"
    m = messages(client)[-1]
    assert m["direction"] == "in" and m["body"] == "2"
    assert m["role"] == "resident" and m["household_id"] == "H-014"


def test_reply_matches_whatever_prefix_the_network_used(client):
    for i, number in enumerate(["09876500002", "919876500002", "+91 98765 00002"]):
        client.post("/webhook/gateway", json=envelope("sms:received", {"message": "DONE", "phoneNumber": number}, f"v{i}"))
    got = [m for m in messages(client) if m["direction"] == "in"]
    assert len(got) == 3 and all(m["role"] == "volunteer" and m["volunteer_id"] == "V-02" for m in got)


def test_duplicate_webhook_is_ignored(client):
    ev = envelope("sms:received", {"message": "1", "sender": REAL_RESIDENT}, "same-id")
    assert client.post("/webhook/gateway", json=ev).json()["result"] == "received"
    assert client.post("/webhook/gateway", json=ev).json()["result"] == "duplicate"
    assert len([m for m in messages(client) if m["direction"] == "in"]) == 1


def test_unknown_sender_is_kept_for_the_coordinator(client):
    client.post("/webhook/gateway", json=envelope("sms:received", {"message": "HELP", "sender": "+919000011111"}, "u1"))
    m = messages(client)[-1]
    assert m["role"] == "unknown" and m["household_id"] is None and m["body"] == "HELP"


def test_virtual_handset_reply_uses_same_path(client):
    client.post("/api/sim/incoming", json={"from": "+910000000005", "text": "HELP"})
    m = messages(client)[-1]
    assert m["channel"] == "sim" and m["household_id"] == "H-005" and m["role"] == "resident"


def test_bad_webhook_body_is_rejected(client):
    assert client.post("/webhook/gateway", content=b"not json").status_code == 400


def test_register_webhooks_and_health(client):
    r = client.post("/api/gateway/register-webhook").json()
    assert len(r["result"]) == 4
    h = client.get("/api/health").json()
    assert h["backend"] == "gateway" and h["gateway"]["ok"] is True
