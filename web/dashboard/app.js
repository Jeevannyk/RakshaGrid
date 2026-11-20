/* Coordinator dashboard: status strip, ward cards, ranked queue, map, message log.
   Demo controls (simulator and SMS tools) live in a drawer. All text goes in with textContent:
   SMS bodies and names are untrusted. */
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

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function setChip(id, text, level) {
  const e = $(id);
  e.textContent = text;
  e.className = "chip" + (level ? " " + level : "");
}

function formMessage(text, bad) {
  const e = $("form-msg");
  e.textContent = text;
  e.className = bad ? "bad" : "";
}

/* ---------------------------------------------------------------- status strip */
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
    setChip("chip-quota", `Real SMS (24 h): ${used}/${limit}`, used >= limit ? "bad" : used >= limit * 0.8 ? "warn" : "");
    $("btn-backend").textContent = h.backend === "gateway" ? "Switch to simulator" : "Switch to real SMS";
  } catch (e) {
    setChip("chip-gw", "Hub unreachable", "bad");
  }
}

$("btn-backend").addEventListener("click", async () => {
  await post("/api/config/backend", { backend: currentBackend === "gateway" ? "simulator" : "gateway" });
  refreshHealth();
});

/* ---------------------------------------------------------------- message log */
function renderLog(messages) {
  const list = $("log");
  const stick = list.scrollTop + list.clientHeight >= list.scrollHeight - 30;
  list.replaceChildren(...messages.map((m) => {
    const li = el("li");
    const meta = el("div", "meta");
    const dir = el("span", m.direction, m.direction === "in" ? "IN" : "OUT");
    const who = m.direction === "in" ? m.from_number : m.to_number;
    const status = el("span", "status " + m.delivery_status,
                      m.delivery_status + (m.parsed_type ? " · read as " + m.parsed_type : "") + (m.error ? " (" + m.error + ")" : ""));
    meta.append(
      new Date(m.ts).toLocaleTimeString() + " ", dir,
      ` ${who || "?"} [${m.channel}${m.role ? ", " + m.role : ""}${m.household_id ? ", " + m.household_id : ""}${m.volunteer_id ? ", " + m.volunteer_id : ""}]`,
      status,
    );
    li.append(meta, el("div", "body", m.body));
    return li;
  }));
  if (stick) list.scrollTop = list.scrollHeight;
}

async function refreshLog() {
  try { renderLog(await api("/api/messages?limit=100")); } catch (_) { /* hub restarting */ }
}

/* ---------------------------------------------------------------- queue, ward cards, selection */
const STATUS = {
  UNALERTED: ["not alerted", ""], ALERTED: ["waiting for reply", "wait"], SILENT: ["silent", "bad"],
  REPLIED_SAFE: ["replied safe", "ok"], REPLIED_HELP: ["asked for help", "bad"],
  ESCALATED: ["needs a volunteer", "bad"], DISPATCHED: ["volunteer sent", "ok"], CLOSED: ["closed", "ok"],
};

let queueData = null, selectedId = null, showAll = false, lastKey = "";
let candidates = [], tasksData = [], lastTasksKey = "";

/* One line of feedback under the ward cards. Click it to dismiss. */
function notify(text, level) {
  const n = $("notice");
  n.textContent = text;
  n.className = level || "";
  n.hidden = !text;
}
$("notice").addEventListener("click", () => notify(""));

async function act(path, body, okText) {
  try {
    const r = await post(path, body || {});
    const failed = r && r.notified === false;
    notify(failed ? `${okText} but the SMS failed: ${r.notice.error}. Use "Resend SMS" when the gateway is back.`
                  : okText, failed ? "bad" : "ok");
    await Promise.all([refreshQueue(true), refreshTasks(true), refreshLog(), refreshHealth()]);
  } catch (err) { notify(err.message, "bad"); }
}

/* Will this dispatch use a real SMS? Only when the backend is REAL and the volunteer has a real phone. */
function smsNote(volunteer) {
  return currentBackend === "gateway" && !volunteer.is_simulated
    ? "This sends 1 real SMS to a real phone." : "No real SMS is sent (simulated).";
}

function dispatchTo(q, c) {
  if (!confirm(`Dispatch ${c.name} (${c.distance_km} km away) to ${q.name}?\n\n${smsNote(c)}`)) return;
  act("/api/dispatch", { household_id: q.id, volunteer_id: c.id }, `Dispatched ${c.name} to ${q.name}`);
}

function candidatesBlock(q) {
  const box = el("div", "cands");
  if (q.status === "CLOSED") return box;
  if (q.status === "DISPATCHED") {
    box.append(el("div", "muted", "A volunteer is on the way. See Volunteer tasks."));
    return box;
  }
  box.append(el("div", "muted", q.status === "ESCALATED"
    ? "The volunteer could not go. Choose someone else:" : "Nearest volunteers (straight-line distance):"));
  const nearest = candidates.find((c) => c.eligible);
  for (const c of candidates) {
    const row = el("div", "cand");
    row.append(el("span", "who", `${c.name} · ${c.distance_km} km`));
    const note = [c.is_simulated ? "simulated" : "real phone", c.busy ? "on a task" : null,
                  c.declined ? "could not go earlier" : null].filter(Boolean).join(", ");
    row.append(el("span", "why", note));
    const b = el("button", c === nearest ? "primary" : "", c === nearest ? "Dispatch nearest" : "Dispatch");
    b.type = "button";
    b.disabled = c.busy || !c.available;
    b.addEventListener("click", (e) => { e.stopPropagation(); dispatchTo(q, c); });
    row.append(b);
    box.append(row);
  }
  return box;
}

function renderWards() {
  const cards = queueData.wards.map((w) => {
    const rows = queueData.queue.filter((q) => q.ward_id === w.id);
    const alerted = rows.filter((q) => q.status !== "UNALERTED").length;
    const replied = rows.filter((q) => q.status.startsWith("REPLIED")).length;
    const waiting = rows.filter((q) => q.status === "ALERTED" || q.status === "SILENT").length;
    const sent = rows.filter((q) => q.status === "DISPATCHED").length;
    const state = w.risk_state.toLowerCase();
    const card = el("div", "ward " + state);
    const head = el("div", "ward-head");
    head.append(el("strong", "", w.name), el("span", "pill " + state, w.risk_state));
    card.append(head, el("div", "ward-stats",
      `${rows.length} households · ${alerted} alerted · ${replied} replied · ${waiting} waiting · ${sent} volunteer sent`));
    return card;
  });
  $("wards").replaceChildren(...cards);
}

function detailRow(q) {
  const tr = el("tr", "detail");
  const td = el("td");
  td.colSpan = 5;
  td.append(el("div", "", `${q.address || "no address"}${q.landmark ? " · " + q.landmark : ""}`));
  const phone = el("div", "", "Phone: ");
  const link = el("a", "", q.phone || "none");
  if (q.phone) link.href = "tel:" + q.phone.replace(/[^\d+]/g, "");
  phone.append(link, q.is_simulated ? " (simulated)" : " (real)");
  td.append(phone);
  td.append(el("div", "", `Buddy: ${q.buddy_name || "none"}${q.buddy_verdict ? " · said " + q.buddy_verdict.replace("_", " ").toLowerCase() : ""}`));
  td.append(el("div", "muted", `Score ${q.score} = V ${q.factors.V} × R ${q.factors.R} × T ${q.factors.T} × reply ${q.factors.reply}`));
  td.append(candidatesBlock(q));

  const actions = el("div", "detail-actions");
  const stop = (fn) => (e) => { e.stopPropagation(); fn(); };
  const safe = el("button", "", "Mark safe (verified)");
  safe.type = "button";
  safe.addEventListener("click", stop(() => {
    if (confirm(`Mark ${q.name} as verified safe? This removes them from the queue.`))
      act(`/api/households/${q.id}/mark-safe`, {}, `${q.name} marked safe`);
  }));
  actions.append(safe);
  if (q.token && q.buddy_name) {
    const buddy = el("a", "", "Open buddy page");
    buddy.href = "/b/" + q.token;
    buddy.target = "_blank";
    buddy.rel = "noopener";
    buddy.addEventListener("click", (e) => e.stopPropagation());
    actions.append(buddy);
  }
  td.append(actions);
  tr.append(td);
  return tr;
}

function renderQueue() {
  const rows = showAll ? queueData.queue : queueData.queue.slice(0, 12);
  const out = [];
  for (const q of rows) {
    const tr = el("tr", "row" + (q.id === selectedId ? " selected" : ""));
    tr.tabIndex = 0;
    tr.dataset.id = q.id;
    tr.append(el("td", "rank", "#" + q.rank));

    const who = el("td");
    who.append(el("div", "", `${q.name}${q.age ? ", " + q.age : ""}${q.is_simulated ? "" : " (real phone)"}`),
               el("div", "sub", q.ward_name));
    tr.append(who);

    const why = el("td");
    const chips = el("div", "why");
    for (const part of q.reason.split(" · ")) chips.append(el("span", "tag", part));
    why.append(chips);
    tr.append(why);

    const [label, cls] = STATUS[q.status] || [q.status, ""];
    const st = el("td");
    st.append(el("span", "pill " + cls, label));
    tr.append(st);

    tr.append(el("td", "num", q.score.toFixed(1)));

    const choose = () => selectHousehold(q.id === selectedId ? null : q.id, true);
    tr.addEventListener("click", choose);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(); } });
    out.push(tr);
    if (q.id === selectedId) out.push(detailRow(q));
  }
  $("queue").replaceChildren(...out);
  $("btn-queue-all").textContent = showAll ? "Show top 12" : `Show all ${queueData.queue.length}`;
}

async function loadCandidates() {
  candidates = [];
  if (!selectedId) return;
  try { candidates = await api("/api/dispatch/candidates?household_id=" + encodeURIComponent(selectedId)); }
  catch (_) { candidates = []; }
}

async function selectHousehold(id, fromQueue) {
  selectedId = id;
  lastKey = "";
  RakshaMap.select(id, fromQueue);
  await loadCandidates();
  if (queueData) { renderQueue(); renderSelectedBox(); }
  if (!fromQueue && id) {                                          // chosen on the map: bring its row into view
    const row = document.querySelector(`#queue tr[data-id="${id}"]`);
    if (row) row.scrollIntoView({ block: "nearest" });
  }
}

function renderSelectedBox() {
  const box = $("selected-box");
  const q = queueData && queueData.queue.find((x) => x.id === selectedId);
  if (!q) {
    box.replaceChildren(el("p", "muted", "Select a household in the queue (or a dot on the map), then reply for it here."));
    return;
  }
  const row = el("div", "row");
  const add = (label, path, text) => {
    const b = el("button", "", label);
    b.type = "button";
    b.addEventListener("click", () => simulate(path, { household_id: q.id, text }));
    row.append(b);
  };
  add("1 SAFE", "/api/sim/reply", "1");
  add("2 HELP", "/api/sim/reply", "2");
  add("3 WATER (knee)", "/api/sim/reply", "3 2");
  const buddy = el("div", "row");
  if (q.buddy_name) {
    for (const [label, text] of [["Buddy: checked safe", "checked safe"], ["Buddy: needs volunteer", "need volunteer"]]) {
      const b = el("button", "", label);
      b.type = "button";
      b.addEventListener("click", () => simulate("/api/sim/buddy-reply", { household_id: q.id, text }));
      buddy.append(b);
    }
  }
  box.replaceChildren(
    el("div", "", `${q.name} (${q.id})`),
    el("div", "muted", q.is_simulated ? "Simulated household." : "Real phone: its real reply comes by SMS; these buttons only simulate it."),
    row, buddy);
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
  if (selectedId) await loadCandidates();                          // who is free changes as tasks open and close
  const key = JSON.stringify([queueData.queue.map((q) => [q.id, q.score, q.reason, q.status]), selectedId, showAll,
                              queueData.wards.map((w) => w.risk_state), queueData.clock.scale, candidates]);
  if (force || key !== lastKey) {
    lastKey = key;
    renderWards(); renderQueue(); renderSimulator(); renderSelectedBox();
  }
}

/* ---------------------------------------------------------------- volunteer tasks */
const TASK_STATUS = {
  open: ["on the way", "wait"], done: ["done", "ok"], cant: ["could not go", "bad"],
  timeout: ["reassigned", ""], cancelled: ["cancelled", ""],
};

function noticeText(t) {
  const n = t.notice;
  if (!n) return "no SMS";
  if (n.channel === "sim") return "simulated, no SMS";
  if (n.delivery_status === "failed") return "SMS FAILED: " + (n.error || "unknown error");
  return "SMS " + n.delivery_status;
}

function renderTasks() {
  const open = tasksData.filter((t) => t.status === "open").length;
  $("tasks-hint").textContent = open ? `${open} open` : "";
  if (!tasksData.length) {
    $("tasks").replaceChildren(el("li", "muted", "No tasks yet. Select a household in the queue and dispatch a volunteer."));
    return;
  }
  $("tasks").replaceChildren(...tasksData.map((t) => {
    const li = el("li");
    const line = el("div", "line");
    const [label, cls] = TASK_STATUS[t.status] || [t.status, ""];
    line.append(el("strong", "", `Task ${t.id}`), `${t.household.name} → ${t.volunteer.name}`,
                el("span", "pill " + cls, label));
    const sub = [`${t.distance_km} km`, noticeText(t)];
    if (t.status === "open" && t.waiting_min !== null) sub.push(`waiting ${t.waiting_min} min`);
    li.append(line, el("div", "sub", sub.join(" · ")));

    if (t.status === "open") {
      const acts = el("div", "acts");
      const btn = (label, cls2, fn) => { const b = el("button", cls2, label); b.type = "button"; b.addEventListener("click", fn); acts.append(b); };
      if (t.overdue) li.append(el("div", "sub", "No answer yet: you can reassign this task."));
      btn("Reassign", t.overdue ? "warn" : "", () => {
        if (confirm(`Take Task ${t.id} from ${t.volunteer.name} and send it to the next nearest volunteer?\n\nThis may send 1 real SMS.`))
          act(`/api/tasks/${t.id}/reassign`, {}, `Task ${t.id} reassigned`);
      });
      btn("Mark done", "", () => {
        if (confirm(`Record Task ${t.id} as DONE?`)) act(`/api/tasks/${t.id}/done`, {}, `Task ${t.id} marked done`);
      });
      if (t.notice && t.notice.delivery_status === "failed") {
        btn("Resend SMS", "warn", () => {
          if (confirm(`Send the task SMS to ${t.volunteer.name} again?\n\nThis uses 1 real SMS.`))
            act(`/api/tasks/${t.id}/resend`, {}, `Task ${t.id} SMS resent`);
        });
      }
      const page = el("a", "", "Volunteer page");
      page.href = "/v/" + t.volunteer.token;
      page.target = "_blank";
      page.rel = "noopener";
      acts.append(page);
      li.append(acts);
    }
    return li;
  }));
}

function renderSimTasks() {
  const box = $("sim-tasks");
  const open = tasksData.filter((t) => t.status === "open" && t.volunteer.is_simulated);
  if (!open.length) {
    box.replaceChildren(el("p", "muted", "No open task for a simulated volunteer. (A real volunteer replies from the phone or the volunteer page.)"));
    return;
  }
  box.replaceChildren(...open.map((t) => {
    const row = el("div", "row");
    row.append(`Task ${t.id}: ${t.volunteer.name}`);
    for (const [label, text] of [["DONE", "DONE"], ["CANT", "CANT"]]) {
      const b = el("button", "", label);
      b.type = "button";
      b.addEventListener("click", () => simulate("/api/sim/volunteer-reply", { volunteer_id: t.volunteer.id, text }));
      row.append(b);
    }
    return row;
  }));
}

async function refreshTasks(force) {
  try { tasksData = await api("/api/tasks"); } catch (_) { return; }
  const key = JSON.stringify(tasksData.map((t) => [t.id, t.status, t.waiting_min, t.overdue, t.notice && t.notice.delivery_status]));
  if (force || key !== lastTasksKey) { lastTasksKey = key; renderTasks(); renderSimTasks(); }
}

async function simulate(path, body) {
  try {
    await post(path, body || {});
    formMessage("");
    await Promise.all([refreshQueue(true), refreshTasks(true), refreshLog()]);
  } catch (err) { formMessage(err.message, true); }
}

$("btn-queue-all").addEventListener("click", () => { showAll = !showAll; lastKey = ""; if (queueData) renderQueue(); });
document.querySelectorAll("[data-ward-state]").forEach((b) => b.addEventListener("click", () =>
  simulate("/api/sim/ward-state", { ward_id: $("sim-ward").value, state: b.dataset.wardState })));
$("btn-sim-alert").addEventListener("click", () => simulate("/api/sim/alert", { ward_id: $("sim-ward").value }));
document.querySelectorAll("[data-scale]").forEach((b) => b.addEventListener("click", () =>
  simulate("/api/sim/clock", { scale: Number(b.dataset.scale) })));
document.querySelectorAll("[data-advance]").forEach((b) => b.addEventListener("click", () =>
  simulate("/api/sim/clock", { advance_hours: Number(b.dataset.advance) })));
$("btn-sim-reset").addEventListener("click", () => simulate("/api/sim/reset"));

/* ---------------------------------------------------------------- demo drawer */
function toggleDrawer(open) {
  const drawer = $("drawer");
  drawer.hidden = !open;
  $("btn-demo").setAttribute("aria-expanded", String(open));
}
$("btn-demo").addEventListener("click", () => toggleDrawer($("drawer").hidden));
$("btn-drawer-close").addEventListener("click", () => toggleDrawer(false));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") toggleDrawer(false); });

/* ---------------------------------------------------------------- SMS tools (inside the drawer) */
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
    refreshLog(); refreshQueue(true);
  } catch (err) { formMessage(err.message, true); }
});

let realInfo = { message: "", recipients: [], sms_parts_needed: 0 };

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

/* ---------------------------------------------------------------- start */
async function init() {
  $("btn-india").addEventListener("click", () => RakshaMap.showIndia());
  $("btn-wards").addEventListener("click", () => RakshaMap.showWards());

  const info = await api("/api/map/info").catch(() => ({ available: false }));
  setChip("chip-map", info.available ? `Map: India offline (${(info.size_mb / 1000).toFixed(1)} GB)` : "Map: file missing",
          info.available ? "ok" : "bad");

  let tileErrors = 0;
  RakshaMap.init(
    (msg) => { if (++tileErrors === 1) setChip("chip-map", "Map: tile error - " + msg.slice(0, 60), "warn"); },
    (id) => selectHousehold(id === selectedId ? null : id, false),
  );
  const [h, v] = await Promise.all([api("/api/households"), api("/api/volunteers")]);
  RakshaMap.setData(h, v);
  loadRealInfo().catch(() => {});
  RakshaMap.showWards();

  refreshHealth(); refreshLog(); refreshQueue(); refreshTasks();
  setInterval(refreshHealth, 5000);
  setInterval(refreshLog, 2000);
  setInterval(refreshQueue, 2000);
  setInterval(refreshTasks, 2000);
}

init();
