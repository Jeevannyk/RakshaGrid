/* Coordinator dashboard: status strip, offline map, ranked queue, simulator, message log, SMS tools. */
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
let realInfo = { message: "", recipients: [], sms_parts_needed: 0 };

async function loadRegistry() {
  const [h, v] = await Promise.all([api("/api/households"), api("/api/volunteers")]);
  RakshaMap.setData(h, v);
}

async function loadRealInfo() {
  realInfo = await api("/api/real-recipients");
  const names = realInfo.recipients.map((r) => `${r.name} (${r.id})`);
  $("real-list").textContent = names.length
    ? "Will send to: " + names.join(", ")
    : "No real phones yet: fill in real_phones in config/local.json and restart the hub.";
  $("real-msg").textContent = names.length
    ? `Saved message (broadcast_message in config/local.json): "${realInfo.message}"` : "";
}

$("form-real").addEventListener("submit", async (e) => {
  e.preventDefault();
  const names = realInfo.recipients.map((r) => `${r.name} (${r.id})`);
  if (!names.length) { formMessage("No real phones configured.", true); return; }
  const ok = confirm(
    `Send the saved message to ${names.length} real phone(s)?\n\n${names.join("\n")}\n\n` +
    `"${realInfo.message}"\n\nThis uses ${realInfo.sms_parts_needed} real SMS. ${$("chip-quota").textContent}`);
  if (!ok) return;
  const btn = $("btn-real");
  btn.disabled = true;                              // one click = one send
  try {
    const sent = await post("/api/sms/send-real", {});
    const failed = sent.filter((m) => m.delivery_status === "failed");
    formMessage(failed.length ? `${failed.length} of ${sent.length} failed: ${failed[0].error}`
                              : `Sent to ${sent.length} real phone(s).`, failed.length > 0);
    refreshLog(); refreshHealth();
  } catch (err) {
    formMessage(err.message, true);
  } finally {
    btn.disabled = false;
  }
});

/* ---------- ranked queue + simulator (every action goes through the same code a real SMS does) ---------- */
let queueData = null, expandedId = null, showAll = false, lastQueueKey = "";

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

async function simulate(path, body) {
  try {
    await post(path, body || {});
    await Promise.all([refreshQueue(true), refreshLog()]);
  } catch (err) { formMessage(err.message, true); }
}

function actionsFor(q) {
  const box = el("div", "actions");
  box.addEventListener("click", (e) => e.stopPropagation());     // a button click must not fold the row
  const add = (label, path, text) => {
    const b = el("button", "", label);
    b.type = "button";
    b.addEventListener("click", () => simulate(path, { household_id: q.id, text }));
    box.append(b);
  };
  add("1 SAFE", "/api/sim/reply", "1");
  add("2 HELP", "/api/sim/reply", "2");
  add("3 WATER (knee)", "/api/sim/reply", "3 2");
  if (q.buddy_name) {
    add("Buddy: checked safe", "/api/sim/buddy-reply", "checked safe");
    add("Buddy: needs volunteer", "/api/sim/buddy-reply", "need volunteer");
  }
  return box;
}

function renderQueue() {
  const rows = showAll ? queueData.queue : queueData.queue.slice(0, 12);
  $("queue").replaceChildren(...rows.map((q) => {
    const li = el("li", expandedId === q.id ? "open" : "");
    const top = el("div", "top");
    top.append(el("span", "rank", "#" + q.rank),
               el("span", "name", q.name + (q.is_simulated ? "" : " (real phone)")),
               el("span", "score", q.score.toFixed(1)));
    li.append(top, el("div", "reason", q.reason));
    li.addEventListener("click", () => { expandedId = expandedId === q.id ? null : q.id; lastQueueKey = ""; renderQueue(); });
    if (expandedId === q.id) li.append(actionsFor(q));
    return li;
  }));
  $("btn-queue-all").textContent = showAll ? "Show top 12" : `Show all ${queueData.queue.length}`;
  $("queue-hint").textContent = "score = V x R x T x reply";
}

function renderSimulator() {
  const select = $("sim-ward");
  if (select.options.length !== queueData.wards.length) {
    select.replaceChildren(...queueData.wards.map((w) => { const o = el("option", "", w.name); o.value = w.id; return o; }));
  }
  const ward = queueData.wards.find((w) => w.id === select.value);
  document.querySelectorAll("[data-ward-state]").forEach((b) =>
    b.classList.toggle("on", !!ward && ward.risk_state === b.dataset.wardState));
  const c = queueData.clock;
  document.querySelectorAll("[data-scale]").forEach((b) => b.classList.toggle("on", Number(b.dataset.scale) === c.scale));
  setChip("chip-clock", `Hub clock x${c.scale} ${new Date(c.hub_time).toLocaleTimeString()}`, c.scale !== 1 ? "warn" : "");
}

async function refreshQueue(force) {
  try {
    queueData = await api("/api/queue");
  } catch (_) { return; }                                          // hub restarting
  RakshaMap.setQueue(queueData.queue);
  const key = JSON.stringify([queueData.queue.map((q) => [q.id, q.score, q.reason]), expandedId, showAll,
                              queueData.wards.map((w) => w.risk_state), queueData.clock.scale]);
  if (force || key !== lastQueueKey) { lastQueueKey = key; renderQueue(); renderSimulator(); }
}

$("btn-queue-all").addEventListener("click", () => { showAll = !showAll; lastQueueKey = ""; if (queueData) renderQueue(); });
document.querySelectorAll("[data-ward-state]").forEach((b) => b.addEventListener("click", () =>
  simulate("/api/sim/ward-state", { ward_id: $("sim-ward").value, state: b.dataset.wardState })));
$("btn-sim-alert").addEventListener("click", () => simulate("/api/sim/alert", { ward_id: $("sim-ward").value }));
document.querySelectorAll("[data-scale]").forEach((b) => b.addEventListener("click", () =>
  simulate("/api/sim/clock", { scale: Number(b.dataset.scale) })));
document.querySelectorAll("[data-advance]").forEach((b) => b.addEventListener("click", () =>
  simulate("/api/sim/clock", { advance_hours: Number(b.dataset.advance) })));
$("btn-sim-reset").addEventListener("click", () => simulate("/api/sim/reset"));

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
  loadRealInfo().catch(() => {});
  RakshaMap.showWards();

  refreshHealth(); refreshLog(); refreshQueue();
  setInterval(refreshHealth, 5000);
  setInterval(refreshLog, 2000);
  setInterval(refreshQueue, 2000);
}

init();
