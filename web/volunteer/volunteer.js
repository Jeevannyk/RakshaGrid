/* Volunteer page: one task at a time, two big buttons. Opened from /v/<token>. Text goes in with textContent. */
const token = location.pathname.split("/").filter(Boolean).pop();
const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

let shownTaskId;                                                     // redraw only when the task changes, so a tap is never lost

async function load() {
  const res = await fetch(`/api/volunteer/${encodeURIComponent(token)}`);
  if (!res.ok) { $("task").replaceChildren(el("div", "banner bad", "This link is not valid.")); return; }
  const data = await res.json();
  $("who").textContent = data.volunteer.name;
  const id = data.task ? data.task.id : null;
  if (id !== shownTaskId) { shownTaskId = id; renderTask(data.task); }
  $("history").replaceChildren(...data.history.map((h) => {
    const li = el("li");
    li.append(`${h.name} `, el("span", "pill", h.status === "done" ? "done" : h.status));
    return li;
  }));
  if (!data.history.length) $("history").replaceChildren(el("li", "muted", "None yet."));
}

function renderTask(t) {
  const box = $("task");
  if (!t) {
    box.replaceChildren(el("div", "card", "No task right now. Keep your phone on and charged."));
    return;
  }
  const card = el("div", "card");
  card.append(el("h2", "", `Task ${t.id}: ${t.name}${t.age ? ", " + t.age : ""}`));
  const tags = el("div", "tags");
  for (const part of (t.reason || "").split(" · ").filter(Boolean)) tags.append(el("span", "tag", part));
  card.append(tags);
  card.append(el("div", "", `${t.address || ""}${t.landmark ? " · " + t.landmark : ""}`));
  card.append(el("div", "muted", `${t.ward} · about ${t.distance_km} km from your base`));
  if (t.buddy_name) card.append(el("div", "muted", `Neighbour (buddy): ${t.buddy_name}`));
  if (t.phone) {
    const a = el("a", "call", "Call the household");
    a.href = "tel:" + t.phone.replace(/[^\d+]/g, "");
    card.append(a);
  }
  const actions = el("div", "actions");
  const done = el("button", "primary", "DONE");
  const cant = el("button", "", "CAN'T");
  done.type = cant.type = "button";
  done.addEventListener("click", () => reply("DONE", [done, cant]));
  cant.addEventListener("click", () => reply("CANT", [done, cant]));
  actions.append(done, cant);
  card.append(actions);
  box.replaceChildren(card);
}

async function reply(text, buttons) {
  buttons.forEach((b) => (b.disabled = true));                      // one tap is one reply
  try {
    const res = await fetch(`/api/volunteer/${encodeURIComponent(token)}/reply`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    $("msg").textContent = text === "DONE" ? "Thank you. Marked as done." : "Noted. The coordinator will find someone else.";
    $("msg").className = "";
  } catch (err) {
    $("msg").textContent = err.message;
    $("msg").className = "bad";
  }
  load();
}

load();
setInterval(load, 3000);
