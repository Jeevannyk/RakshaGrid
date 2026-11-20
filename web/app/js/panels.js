/* Coordinator pages that are not the overview: volunteer tasks, the message log, and demo controls
   (the simulator and the SMS tools, kept off the main screens). */
(function () {
    const { html, Pill, Icon, TASK_STATUS, shortWard, words, clock, sortWards } = RG;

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
        <a className="btn btn-sm" href=${"/volunteer/" + t.volunteer.token} target="_blank" rel="noopener">Volunteer page</a>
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
  /* What the gateway phone just sent the hub, and what the hub did with it: the first thing to check when a reply "did not arrive". */
  function GatewayActivity({ activity }) {
    const rows = (activity || []).slice(0, 8);
    return html`<section className="card gw-activity">
      <div className="card-head"><h2>From the gateway phone</h2><span className="muted">newest first</span></div>
      ${rows.length ? rows.map((a) => html`<div key=${a.id} className="gw-row">
        <span className="gw-time">${clock(a.ts)}</span>
        <span className="gw-what"><b>${a.event.replace("sms:", "")}</b>${a.sender ? " · " + a.sender : ""}${a.text ? " · “" + a.text + "”" : ""}</span>
        <span className=${"gw-out" + (/rejected|unknown number|duplicate/.test(a.outcome) ? " warn" : "")}>${a.outcome}</span>
      </div>`) : html`<p className="muted">Nothing yet. A reply from a phone appears here the moment the gateway forwards it. If you sent one and nothing shows, it never reached the hub.</p>`}
    </section>`;
  }

  function MessagesPage({ messages, activity }) {
    const newestFirst = messages.slice().reverse();
    return html`<div className="msg-list">
      <${GatewayActivity} activity=${activity} />
      ${!messages.length ? html`<div className="card empty">No messages yet.</div>` : null}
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

  Object.assign(RG, { TasksPage, MessagesPage });
})();
