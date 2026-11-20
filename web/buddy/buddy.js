/* Buddy page: a neighbour is told when someone they look out for needs help. Opened from /b/<token>.
   No SMS is ever sent to a buddy; this page is how they hear. Text goes in with textContent. */
const token = location.pathname.split("/").filter(Boolean).pop();
const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

const VERDICT = { CHECKED_SAFE: "You said: checked, safe", NEED_VOLUNTEER: "You said: needs a volunteer" };

async function load() {
  const res = await fetch(`/api/buddy/${encodeURIComponent(token)}`);
  if (!res.ok) { $("banner").replaceChildren(el("div", "banner bad", "This link is not valid.")); return; }
  const d = await res.json();
  const h = d.household;
  $("who").textContent = d.buddy_name || "Buddy";

  // The banner says the one thing that matters most right now.
  const kinds = d.alerts.map((a) => a.kind);
  let banner;
  if (h.status === "CLOSED") banner = ["ok", `${h.name} has been visited and is closed.`];
  else if (d.volunteer_on_the_way) banner = ["warn", `A volunteer is on the way to ${h.name}.`];
  else if (kinds.includes("HELP")) banner = ["bad", `${h.name} has asked for help. Please check if you can.`];
  else banner = ["ok", `No alert for ${h.name} right now.`];
  $("banner").replaceChildren(el("div", "banner " + banner[0], banner[1]));

  const card = el("div", "card");
  card.append(el("h2", "", `${h.name}${h.age ? ", " + h.age : ""}`));
  const tags = el("div", "tags");
  for (const f of h.flags) tags.append(el("span", "tag", f.replace("_", " ")));
  card.append(tags, el("div", "", `${h.address || ""}${h.landmark ? " · " + h.landmark : ""}`), el("div", "muted", h.ward));
  if (h.phone) {
    const a = el("a", "call", "Call " + h.name.split(" ")[0]);
    a.href = "tel:" + h.phone.replace(/[^\d+]/g, "");
    card.append(a);
  }
  if (d.verdict) card.append(el("div", "muted", VERDICT[d.verdict] || d.verdict));
  $("person").replaceChildren(card);

  if (!$("actions").firstChild) {                                    // built once, so a tap is not lost to a refresh
    const actions = el("div", "actions");
    const safe = el("button", "primary", "I checked: safe");
    const need = el("button", "danger", "Needs a volunteer");
    safe.type = need.type = "button";
    safe.addEventListener("click", () => reply("checked safe", [safe, need]));
    need.addEventListener("click", () => reply("need volunteer", [safe, need]));
    actions.append(safe, need);
    $("actions").append(actions);
  }

  $("alerts").replaceChildren(...(d.alerts.length ? d.alerts.map((a) => {
    const li = el("li");
    li.append(el("span", "muted", new Date(a.ts).toLocaleTimeString() + "  "), a.text);
    return li;
  }) : [el("li", "muted", "Nothing yet.")]));
}

async function reply(text, buttons) {
  buttons.forEach((b) => (b.disabled = true));
  try {
    const res = await fetch(`/api/buddy/${encodeURIComponent(token)}/reply`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    $("msg").textContent = "Thank you. The coordinator can see your answer.";
    $("msg").className = "";
  } catch (err) {
    $("msg").textContent = err.message;
    $("msg").className = "bad";
  }
  buttons.forEach((b) => (b.disabled = false));
  load();
}

load();
setInterval(load, 3000);
