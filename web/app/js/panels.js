/* Coordinator pages that are not the dashboard: volunteer tasks and the message log. */
(function () {
    const { html, Pill, Icon, TASK_STATUS, shortWard, words, clock, sortWards } = RG;

  /* ---------------------------------------------------------------- tasks */
  function noticeText(t) {
    const n = t.notice;
    if (!n) return "no SMS";
    if (n.channel === "sim") return "simulated";
    if (n.delivery_status === "failed") return "SMS failed: " + (n.error || "unknown error");
    return "SMS " + n.delivery_status;
  }

  function TaskCard({ t, onReassign, onDone, onResend }) {
    const [label, tone] = TASK_STATUS[t.status] || [t.status, "muted"];
    const open = t.status === "open";
    const failed = t.notice && t.notice.delivery_status === "failed";
    const awaiting = open && t.auto && !t.accepted;
    return html`<div className=${"task-card" + (t.overdue ? " overdue" : "") + (t.status === "done" ? " is-done" : "") + (t.status === "cant" ? " is-cant" : "")}>
      <div className="task-top"><b>Task ${t.id}</b><span className="task-tags">${t.auto ? html`<${Pill} tone="info">auto<//>` : null}<${Pill} tone=${tone}>${label}<//></span></div>
      <div className="task-line">${t.household.name}<span className="arrow">→</span>${t.volunteer.name}</div>
      <div className="muted">
        ${t.distance_km} km · ${noticeText(t)}${open && t.waiting_min !== null ? " · waiting " + t.waiting_min + " min" : ""}
      </div>
      ${awaiting ? html`<div className="note">Waiting for YES${t.accept_left_min !== null ? " · " + t.accept_left_min + " min left" : ""}, then the next volunteer</div>` : null}
      ${open && t.auto && t.accepted ? html`<div className="note ok">Accepted, on the way</div>` : null}
      ${t.overdue && !t.auto ? html`<div className="note warn">No answer yet. Reassign?</div>` : null}
      ${open ? html`<div className="row">
        <button className=${"btn btn-sm " + (t.overdue ? "btn-warn" : "")} onClick=${() => onReassign(t)}>Reassign</button>
        <button className="btn btn-sm" onClick=${() => onDone(t)}>Mark done</button>
        ${failed ? html`<button className="btn btn-sm btn-warn" onClick=${() => onResend(t)}>Resend SMS</button>` : null}
        <a className="btn btn-sm" href=${"/volunteer/" + t.volunteer.token} target="_blank" rel="noopener">Volunteer page</a>
      </div>` : null}
    </div>`;
  }

  function TasksPage({ tasks, auto, onReassign, onDone, onResend, onStop, onTurnOn, onSendNow }) {
    return html`<div>
      <${AutoPanel} auto=${auto} onStop=${onStop} onTurnOn=${onTurnOn} onSendNow=${onSendNow} />
      ${tasks.length
        ? html`<div className="grid-cards">
            ${tasks.map((t) => html`<${TaskCard} key=${t.id} t=${t} onReassign=${onReassign} onDone=${onDone} onResend=${onResend} />`)}
          </div>`
        : html`<div className="card empty">No tasks yet. Volunteers are assigned here when a ward goes Critical, or by hand from the Dashboard.</div>`}
    </div>`;
  }

  /* ---------------------------------------------------------------- automatic assignment (top of the Volunteer tasks page) */
  function AutoPanel({ auto, onStop, onTurnOn, onSendNow }) {
    if (!auto) return null;
    if (typeof auto.max_auto !== "number" || typeof auto.open_auto !== "number") {      // an older hub that does not know these fields
      return html`<section className="auto-banner off"><div className="auto-head"><b>The hub is running an older version</b>
        <span className="muted">Stop it (Ctrl+C), start it again, then refresh this page.</span></div></section>`;
    }
    if (!auto.enabled) {
      return html`<section className="auto-banner off">
        <div className="auto-head"><b>Auto-assign is stopped</b>
          <span className="muted">Assign by hand from the Dashboard.</span>
          <button className="btn btn-sm btn-primary" onClick=${onTurnOn}>Turn on</button></div>
      </section>`;
    }
    const { pending, recent } = auto;
    const good = (a) => a === "assigned" || a === "accepted";
    const capped = auto.waiting > 0 && auto.open_auto >= auto.max_auto;
    return html`<section className="auto-banner" aria-live="polite">
      <div className="auto-head">
        <b>Auto-assign is ON</b>
        <span className="muted">${auto.open_auto} of ${auto.max_auto} automatic tasks active · ${auto.waiting} home${auto.waiting === 1 ? "" : "s"} waiting</span>
        <span className="auto-btns">
          <button className="btn btn-sm btn-primary" disabled=${!pending.length} onClick=${onSendNow}>Send now</button>
          <button className="btn btn-sm" onClick=${onStop}>Stop</button>
        </span>
      </div>
      ${pending.map((p) => html`<div key=${p.household_id} className="auto-row">
        <span className="auto-count">${p.seconds_left}s</span>
        <div className="auto-what">
          <span><b>${p.household}</b><span className="arrow">→</span>${p.volunteer} <span className="muted">· ${p.distance_km} km${p.reason ? " · " + p.reason : ""}</span></span>
          <div className="assign-bar"><i style=${{ width: Math.round((100 * p.seconds_left) / Math.max(1, p.total_s)) + "%" }}></i></div>
        </div>
      </div>`)}
      ${recent.slice(0, 4).map((r) => html`<div key=${r.id} className=${"auto-event " + (good(r.action) ? "good" : "warn")}>
        <span className="auto-mark">${good(r.action) ? "✓" : "!"}</span>${r.text}
      </div>`)}
      ${!pending.length && !recent.length ? html`<div className="muted">Watching for a Critical ward.</div>` : null}
      ${capped ? html`<div className="note warn">Limit of ${auto.max_auto} reached. Assign the rest by hand.</div>`
        : auto.waiting > 0 && auto.free_volunteers === 0 ? html`<div className="note warn">No free volunteer for ${auto.waiting} home${auto.waiting === 1 ? "" : "s"}. Assign by hand.</div>` : null}
      <div className="muted auto-foot">Real phones (Lakshmi Amma, Rohan) are always assigned by hand.</div>
    </section>`;
  }

  /* ---------------------------------------------------------------- messages */
  /* What the gateway phone just sent the hub, and what the hub did with it: the first thing to check when a reply "did not arrive". */
  function GatewayActivity({ activity }) {
    const rows = (activity || []).slice(0, 8);
    return html`<section className="card gw-activity">
      <div className="card-head"><h2>From the gateway phone</h2></div>
      ${rows.length ? rows.map((a) => html`<div key=${a.id} className="gw-row">
        <span className="gw-time">${clock(a.ts)}</span>
        <span className="gw-what"><b>${a.event.replace("sms:", "")}</b>${a.sender ? " · " + a.sender : ""}${a.text ? " · “" + a.text + "”" : ""}</span>
        <span className=${"gw-out" + (/rejected|unknown number|duplicate/.test(a.outcome) ? " warn" : "")}>${a.outcome}</span>
      </div>`) : html`<div className="muted">Nothing yet.</div>`}
      <details className="help"><summary>Reply not showing?</summary>
        <p>If a reply shows on the gateway phone but not here, it was probably sent as an RCS chat, not an SMS. Turn off Chat features in Google Messages on both phones.</p></details>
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

  Object.assign(RG, { TasksPage, MessagesPage, AutoPanel });
})();
