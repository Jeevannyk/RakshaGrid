/* Coordinator pages that are not the overview: volunteer tasks, the message log, and demo controls
   (the simulator and the SMS tools, kept off the main screens). */
(function () {
  const { useState } = React;
  const { html, Pill, Icon, TASK_STATUS, shortWard, words, clock } = RG;

  /* ---------------------------------------------------------------- tasks */
  function noticeText(t) {
    const n = t.notice;
    if (!n) return "no SMS";
    if (n.channel === "sim") return "simulated, no SMS";
    if (n.delivery_status === "failed") return "SMS failed: " + (n.error || "unknown error");
    return "SMS " + n.delivery_status;
  }

  function TaskCard({ t, onReassign, onDone, onResend }) {
    const [label, tone] = TASK_STATUS[t.status] || [t.status, "muted"];
    const open = t.status === "open";
    const failed = t.notice && t.notice.delivery_status === "failed";
    return html`<div className=${"task-card" + (t.overdue ? " overdue" : "") + (t.status === "done" ? " is-done" : "") + (t.status === "cant" ? " is-cant" : "")}>
      <div className="task-top"><b>Task ${t.id}</b><${Pill} tone=${tone}>${label}<//></div>
      <div className="task-line">${t.household.name}<span className="arrow">→</span>${t.volunteer.name}</div>
      <div className="muted">
        ${t.distance_km} km · ${noticeText(t)}${open && t.waiting_min !== null ? " · waiting " + t.waiting_min + " min" : ""}
      </div>
      ${t.overdue ? html`<div className="note warn">No answer yet. You can reassign this task.</div>` : null}
      ${open ? html`<div className="row">
        <button className=${"btn btn-sm " + (t.overdue ? "btn-warn" : "")} onClick=${() => onReassign(t)}>Reassign</button>
        <button className="btn btn-sm" onClick=${() => onDone(t)}>Mark done</button>
        ${failed ? html`<button className="btn btn-sm btn-warn" onClick=${() => onResend(t)}>Resend SMS</button>` : null}
        <a className="btn btn-sm" href=${"/v/" + t.volunteer.token} target="_blank" rel="noopener">Volunteer page</a>
      </div>` : null}
    </div>`;
  }

  function TasksPage({ tasks, onReassign, onDone, onResend }) {
    if (!tasks.length) {
      return html`<div className="card empty">No tasks yet. Select a household on the Overview and dispatch a volunteer.</div>`;
    }
    return html`<div className="grid-cards">
      ${tasks.map((t) => html`<${TaskCard} key=${t.id} t=${t} onReassign=${onReassign} onDone=${onDone} onResend=${onResend} />`)}
    </div>`;
  }

  /* ---------------------------------------------------------------- messages */
  function MessagesPage({ messages }) {
    if (!messages.length) return html`<div className="card empty">No messages yet.</div>`;
    const newestFirst = messages.slice().reverse();
    return html`<div className="msg-list">
      ${newestFirst.map((m) => {
        const who = m.direction === "in" ? m.from_number : m.to_number;
        const status = m.delivery_status + (m.parsed_type ? " · read as " + m.parsed_type : "");
        return html`<div key=${m.id} className=${"msg " + m.direction}>
          <div className="msg-meta">
            <b>${m.direction === "in" ? "Received" : "Sent"}</b>
            <span>${who || "unknown"}${m.role ? " · " + m.role : ""}${m.household_id ? " · " + m.household_id : ""}${m.volunteer_id ? " · " + m.volunteer_id : ""}</span>
            <span>${clock(m.ts)} · ${m.channel}</span>
            <span>${status}${m.error ? " (" + m.error + ")" : ""}</span>
          </div>
          <div className="msg-body">${m.body}</div>
        </div>`;
      })}
    </div>`;
  }

  /* ---------------------------------------------------------------- demo controls */
  function DemoPage({ queueData, selected, tasks, health, realInfo, onAct, onSwitchMode, onSendReal }) {
    const [ward, setWard] = useState("");
    const [sendTo, setSendTo] = useState("");
    const [sendText, setSendText] = useState("");
    const [simFrom, setSimFrom] = useState("");
    const [simText, setSimText] = useState("");
    const wards = queueData ? queueData.wards : [];
    const wardId = ward || (wards[0] ? wards[0].id : "");
    const current = wards.find((w) => w.id === wardId);
    const scale = queueData ? queueData.clock.scale : 1;
    const simTasks = tasks.filter((t) => t.status === "open" && t.volunteer.is_simulated);
    const live = health && health.backend === "gateway";

    const quiet = (path, body) => onAct(path, body, null);

    return html`<div className="demo-grid">
      <section className="card">
        <div className="card-head"><h2>Text messages (SMS)</h2></div>
        <div className="stack">
          <div className="row">
            <${Pill} tone=${live ? "ok" : "warn"}>${live ? "Real SMS" : "Practice mode: nothing real is sent"}<//>
            <button className="btn btn-sm" onClick=${onSwitchMode}>${live ? "Switch to practice mode" : "Switch to real SMS"}</button>
          </div>
          ${health ? html`<div>
            <div className="row" style=${{ justifyContent: "space-between" }}>
              <span className="muted">Real SMS used in the last 24 hours</span><b>${health.sms_used_24h} / ${health.sms_limit}</b>
            </div>
            <div className="meter"><i style=${{ width: Math.min(100, (100 * health.sms_used_24h) / Math.max(1, health.sms_limit)) + "%" }}></i></div>
          </div>` : null}
          ${health && live ? html`<div className="muted">SMS gateway phone: ${health.gateway.ok ? "connected" : "not reachable (" + health.gateway.detail + ")"}</div>` : null}
        </div>

        <h3>Send a test SMS</h3>
        <form className="stack" onSubmit=${(e) => { e.preventDefault(); onAct("/api/sms/send", { to: sendTo, text: sendText }, "Test SMS sent"); }}>
          <input placeholder="Phone number" value=${sendTo} onChange=${(e) => setSendTo(e.target.value)} required />
          <input placeholder="Message" value=${sendText} onChange=${(e) => setSendText(e.target.value)} required />
          <button className="btn" type="submit">Send</button>
        </form>

        <h3>Send the saved message to all real phones</h3>
        <div className="stack">
          <div className="muted">${realInfo && realInfo.recipients.length
            ? "To: " + realInfo.recipients.map((r) => r.name + " (" + r.id + ")").join(", ")
            : "No real phones set in config/local.json."}</div>
          ${realInfo && realInfo.recipients.length ? html`<div className="note">"${realInfo.message}"</div>` : null}
          <button className="btn btn-primary" disabled=${!realInfo || !realInfo.recipients.length} onClick=${onSendReal}>Send to all real phones</button>
        </div>

        <h3>Reply by phone number (virtual)</h3>
        <form className="stack" onSubmit=${(e) => { e.preventDefault(); onAct("/api/sim/incoming", { from: simFrom, text: simText }, "Virtual reply delivered"); }}>
          <input placeholder="Number, e.g. +910000000005" value=${simFrom} onChange=${(e) => setSimFrom(e.target.value)} required />
          <input placeholder="1 / 2 / 3 / HELP" value=${simText} onChange=${(e) => setSimText(e.target.value)} required />
          <button className="btn" type="submit">Reply</button>
        </form>
      </section>

      <section className="card">
        <div className="card-head"><h2>Scenario (no SMS is sent)</h2></div>
        <div className="stack">
          <div className="row">
            <select value=${wardId} onChange=${(e) => setWard(e.target.value)}>
              ${wards.map((w) => html`<option key=${w.id} value=${w.id}>${shortWard(w.name)}</option>`)}
            </select>
          </div>
          <div className="row">
            ${["NORMAL", "WATCH", "CRITICAL"].map((s) => html`
              <button key=${s} className=${"btn btn-sm" + (current && current.risk_state === s ? " on" : "")}
                onClick=${() => quiet("/api/sim/ward-state", { ward_id: wardId, state: s })}>${s[0] + s.slice(1).toLowerCase()}</button>`)}
            <button className="btn btn-sm" onClick=${() => onAct("/api/sim/alert", { ward_id: wardId }, "Ward alerted (virtual)")}>Alert ward (virtual)</button>
          </div>
          <div className="row">
            <span className="muted">Clock</span>
            ${[1, 30, 120].map((s) => html`
              <button key=${s} className=${"btn btn-sm" + (scale === s ? " on" : "")} onClick=${() => quiet("/api/sim/clock", { scale: s })}>×${s}</button>`)}
            ${[1, 2].map((h) => html`
              <button key=${"h" + h} className="btn btn-sm" onClick=${() => quiet("/api/sim/clock", { advance_hours: h })}>+${h} h</button>`)}
          </div>
          <div className="row"><button className="btn btn-sm" onClick=${() => onAct("/api/sim/reset", {}, "Scenario reset")}>Reset scenario</button></div>
        </div>

        <h3>Replies for the selected household</h3>
        ${selected ? html`<div className="stack">
          <div><b>${selected.name}</b> <span className="muted">${selected.id}${selected.is_simulated ? "" : " · real phone (these buttons only simulate its reply)"}</span></div>
          <div className="row">
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/reply", { household_id: selected.id, text: "1" })}>1 Safe</button>
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/reply", { household_id: selected.id, text: "2" })}>2 Help</button>
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/reply", { household_id: selected.id, text: "3 2" })}>3 Water (knee)</button>
          </div>
          ${selected.buddy_name ? html`<div className="row">
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/buddy-reply", { household_id: selected.id, text: "checked safe" })}>Buddy: checked safe</button>
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/buddy-reply", { household_id: selected.id, text: "need volunteer" })}>Buddy: needs volunteer</button>
          </div>` : null}
        </div>` : html`<p className="muted">Select a household on the Overview first.</p>`}

        <h3>Replies for simulated volunteers</h3>
        ${simTasks.length ? simTasks.map((t) => html`
          <div key=${t.id} className="row" style=${{ marginBottom: "6px" }}>
            <span>Task ${t.id}: ${t.volunteer.name}</span>
            <button className="btn btn-sm btn-ok" onClick=${() => quiet("/api/sim/volunteer-reply", { volunteer_id: t.volunteer.id, text: "DONE" })}>DONE</button>
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/volunteer-reply", { volunteer_id: t.volunteer.id, text: "CANT" })}>CANT</button>
          </div>`) : html`<p className="muted">No open task for a simulated volunteer. Real volunteers reply from their phone or their page.</p>`}
      </section>
    </div>`;
  }

  Object.assign(RG, { TasksPage, MessagesPage, DemoPage });
})();
