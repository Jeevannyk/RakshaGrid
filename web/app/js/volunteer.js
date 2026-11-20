/* The volunteer app, opened from a personal link (/v/<token>). Built for a phone: one task at a time,
   two big buttons. It shows only that volunteer's own task. Text goes in as React children. */
(function () {
  const { useState } = React;
  const { html, api, usePoll, Icon, Pill, words, phoneHref, shortWard, clock } = RG;

  const token = location.pathname.split("/").filter(Boolean).pop();
  const HISTORY = { done: ["Done", "ok"], cant: ["Could not go", "bad"], timeout: ["Reassigned", "muted"], cancelled: ["Cancelled", "muted"] };

  function TaskCard({ task, busy, onReply }) {
    return html`<section className="card task-hero">
      <div className="kicker">Your task</div>
      <h2>${task.name}${task.age ? ", " + task.age : ""}</h2>
      <div className="chips">${(task.reason || "").split(" · ").filter(Boolean).map((r, i) => html`<span key=${i} className="chip">${r}</span>`)}</div>

      <div className="where"><b>${task.address || "Address not recorded"}</b></div>
      ${task.landmark ? html`<div className="muted">${task.landmark}</div>` : null}
      <div className="muted">${shortWard(task.ward)} · about ${task.distance_km} km from your base</div>
      ${task.flags.length ? html`<div className="muted" style=${{ marginTop: "6px" }}>Needs: ${task.flags.map(words).join(", ")}</div>` : null}
      ${task.buddy_name ? html`<div className="muted">Neighbour (buddy): ${task.buddy_name}</div>` : null}

      ${task.phone ? html`<div className="call-link"><a className="btn" href=${phoneHref(task.phone)}><${Icon} name="phone" size=${16} /> Call the household<//></div>` : null}

      ${task.auto && !task.accepted ? html`<div className="note warn">Assigned automatically. Accept within a few minutes or it goes to the next volunteer.</div>
        <button className="btn btn-primary btn-wide" disabled=${busy} onClick=${() => onReply("YES")}>Accept: I'm on my way</button>` : null}
      ${task.auto && task.accepted ? html`<div className="note ok">You accepted this task. Tap Done after you have visited.</div>` : null}

      <div className="vol-actions">
        <button className="btn btn-ok" disabled=${busy} onClick=${() => onReply("DONE")}><${Icon} name="check" size=${18} /> Done<//>
        <button className="btn" disabled=${busy} onClick=${() => onReply("CANT")}>I can't go</button>
      </div>
    </section>`;
  }

  function VolunteerApp() {
    const [state, reload] = usePoll(() => api.get("/api/volunteer/" + encodeURIComponent(token)).catch(() => ({ invalid: true })), 3000);
    const [busy, setBusy] = useState(false);
    const [note, setNote] = useState("");

    async function reply(text) {
      setBusy(true);                                          // one tap is one reply
      try {
        await api.post("/api/volunteer/" + encodeURIComponent(token) + "/reply", { text });
        setNote(text === "DONE" ? "Thank you. Marked as done." : text === "YES" ? "Thank you. The coordinator can see you are on your way." : "Noted. The coordinator will find someone else.");
      } catch (err) { setNote(err.message); }
      setBusy(false);
      reload();
    }

    if (!state) return html`<div className="vol-page"><div className="card empty">Loading…</div></div>`;
    if (state.invalid) return html`<div className="vol-page"><div className="card empty">This link is not valid. Ask the coordinator for a new one.</div></div>`;

    const { volunteer, task, history } = state;
    return html`<div className="vol-page">
      <header className="vol-head">
        <div className="brand-mark">R</div>
        <div><h1>${volunteer.name}</h1><div className="muted">RakshaGrid volunteer</div></div>
        <${Pill} tone=${task ? "info" : "ok"}>${task ? "On a task" : "Available"}<//>
      </header>

      ${task
        ? html`<${TaskCard} task=${task} busy=${busy} onReply=${reply} />`
        : html`<section className="card empty"><b>No task right now</b><p className="muted">Keep your phone on and charged. A new task appears here and arrives by SMS.</p></section>`}
      ${note ? html`<div className="note" role="status">${note}</div>` : null}

      <h3>Earlier tasks</h3>
      ${history.length ? html`<section className="card">
        ${history.map((h) => {
          const [label, tone] = HISTORY[h.status] || [h.status, "muted"];
          return html`<div key=${h.id} className="hist"><span>${h.name}</span><${Pill} tone=${tone}>${label}<//></div>`;
        })}
      </section>` : html`<p className="muted">None yet.</p>`}
    </div>`;
  }

  ReactDOM.createRoot(document.getElementById("root")).render(html`<${VolunteerApp} />`);
})();
