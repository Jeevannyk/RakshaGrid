/* Dashboard skeleton (phase 1): status strip, offline map, message log, SMS link test. */
const $ = (id) => document.getElementById(id);

async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* not JSON */ }
    throw new Error(detail);
  }
  return res.json();
}
const post = (path, body) => api(path, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

function setChip(id, text, level) {
  const el = $(id);
  el.textContent = text;
  el.className = "chip" + (level ? " " + level : "");
}

let currentBackend = "simulator";

async function refreshHealth() {
  try {
    const h = await api("/api/health");
    currentBackend = h.backend;
    setChip("chip-backend", "Backend: " + (h.backend === "gateway" ? "REAL" : "SIMULATED"),
            h.backend === "gateway" ? "ok" : "warn");
    if (h.gateway.ok === null) setChip("chip-gw", "SMS gateway: not in use", "");
    else setChip("chip-gw", "SMS gateway: " + (h.gateway.ok ? "OK" : "DOWN - " + h.gateway.detail), h.gateway.ok ? "ok" : "bad");
    setChip("chip-last", "Last real SMS: " + (h.last_real_send ? new Date(h.last_real_send).toLocaleTimeString() : "none"), "");
    const used = h.sms_used_24h, limit = h.sms_limit;
    setChip("chip-quota", `Real SMS (24 h): ${used}/${limit}`,
            used >= limit ? "bad" : used >= limit * 0.8 ? "warn" : "");
    $("btn-backend").textContent = h.backend === "gateway" ? "Switch to simulator" : "Switch to real SMS";
  } catch (e) {
    setChip("chip-gw", "Hub unreachable", "bad");
  }
}

$("btn-backend").addEventListener("click", async () => {
  await post("/api/config/backend", { backend: currentBackend === "gateway" ? "simulator" : "gateway" });
  refreshHealth();
});

/* ---------- message log (all text goes in with textContent: SMS bodies are untrusted) ---------- */
function renderLog(messages) {
  const list = $("log");
  const stick = list.scrollTop + list.clientHeight >= list.scrollHeight - 30;
  list.replaceChildren(...messages.map((m) => {
    const li = document.createElement("li");
    const meta = document.createElement("div");
    meta.className = "meta";
    const dir = document.createElement("span");
    dir.className = m.direction;
    dir.textContent = m.direction === "in" ? "IN" : "OUT";
    const who = m.direction === "in" ? m.from_number : m.to_number;
    const status = document.createElement("span");
    status.className = "status " + m.delivery_status;
    status.textContent = m.delivery_status + (m.error ? " (" + m.error + ")" : "");
    meta.append(
      new Date(m.ts).toLocaleTimeString() + " ", dir,
      ` ${who || "?"} [${m.channel}${m.role ? ", " + m.role : ""}${m.household_id ? ", " + m.household_id : ""}${m.volunteer_id ? ", " + m.volunteer_id : ""}]`,
      status,
    );
    const body = document.createElement("div");
    body.className = "body";
    body.textContent = m.body;
    li.append(meta, body);
    return li;
  }));
  if (stick) list.scrollTop = list.scrollHeight;
}

async function refreshLog() {
  try { renderLog(await api("/api/messages?limit=100")); } catch (_) { /* hub restarting */ }
}

function formMessage(text, bad) {
  const el = $("form-msg");
  el.textContent = text;
  el.className = bad ? "bad" : "";
}

$("form-send").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const m = await post("/api/sms/send", { to: $("send-to").value, text: $("send-text").value });
    formMessage(`Sent via ${m.backend} (${m.delivery_status}).`, m.delivery_status === "failed");
    refreshLog();
  } catch (err) { formMessage(err.message, true); }
});

$("form-sim").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await post("/api/sim/incoming", { from: $("sim-from").value, text: $("sim-text").value });
    formMessage("Virtual reply delivered to the hub.");
    refreshLog();
  } catch (err) { formMessage(err.message, true); }
});

/* ---------- map ---------- */
async function loadRegistry() {
  const [h, v] = await Promise.all([api("/api/households"), api("/api/volunteers")]);
  RakshaMap.setData(h, v);
}

async function init() {
  $("btn-india").addEventListener("click", () => RakshaMap.showIndia());
  $("btn-wards").addEventListener("click", () => RakshaMap.showWards());

  const info = await api("/api/map/info").catch(() => ({ available: false }));
  setChip("chip-map", info.available ? `Map: India offline (${(info.size_mb / 1000).toFixed(1)} GB)` : "Map: file missing",
          info.available ? "ok" : "bad");

  let tileErrors = 0;
  RakshaMap.init((msg) => {
    if (++tileErrors === 1) setChip("chip-map", "Map: tile error - " + msg.slice(0, 60), "warn");
  });
  await loadRegistry();
  RakshaMap.showWards();

  refreshHealth(); refreshLog();
  setInterval(refreshHealth, 5000);
  setInterval(refreshLog, 2000);
}

init();
