/* Coordinator: ward cards, the ranked queue (cards that slide when the order changes), and the
   household detail sidebar. Text goes in as React children, never as HTML: names and SMS are untrusted. */
(function () {
  const { useRef } = React;
  const { html, useFlip, Icon, Pill, STATUS, shortWard, words, phoneHref } = RG;

  /* ---------------------------------------------------------------- ward cards */
  function WardCards({ data }) {
    if (!data) return html`<div className="ward-grid"></div>`;
    return html`<div className="ward-grid">
      ${data.wards.map((w) => {
        const rows = data.queue.filter((q) => q.ward_id === w.id);
        const replied = rows.filter((q) => q.status.startsWith("REPLIED")).length;
        const waiting = rows.filter((q) => q.status === "ALERTED" || q.status === "SILENT").length;
        const sent = rows.filter((q) => q.status === "DISPATCHED").length;
        const state = w.risk_state.toLowerCase();
        return html`<div key=${w.id} className=${"ward-card " + state}>
          <div className="ward-top">
            <span className="ward-name">${shortWard(w.name)}</span>
            <${Pill} tone=${state}>${w.risk_state}<//>
          </div>
          <div className="ward-stats">
            <div><b>${rows.length}</b><span>households</span></div>
            <div><b>${replied}</b><span>replied</span></div>
            <div><b>${waiting}</b><span>waiting</span></div>
            <div><b>${sent}</b><span>volunteer sent</span></div>
          </div>
        </div>`;
      })}
    </div>`;
  }

  /* ---------------------------------------------------------------- the queue */
  const sevClass = (q) => (q.factors.V >= 5 ? "sev-high" : q.factors.V === 4 ? "sev-mid" : q.factors.V === 3 ? "sev-low" : "");

  function HouseholdCard({ q, selected, onSelect }) {
    const [label, tone] = STATUS[q.status] || [q.status, "muted"];
    const choose = () => onSelect(q.id);
    return html`<div data-flip=${q.id} className=${"hh " + sevClass(q) + (selected ? " selected" : "")}
        role="button" tabIndex="0" onClick=${choose}
        onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(); } }}>
      <div className="hh-rank">${q.rank}</div>
      <div>
        <div className="hh-title">
          <b>${q.name}</b>
          ${q.age ? html`<span className="muted">${q.age}</span>` : null}
          ${!q.is_simulated ? html`<span className="real-badge">real phone</span>` : null}
        </div>
        <div className="hh-sub">${shortWard(q.ward_name)}</div>
        <div className="chips">
          ${q.reason.split(" · ").map((r, i) => html`<span key=${i} className="chip">${r}</span>`)}
        </div>
      </div>
      <div className="hh-side">
        <div className="score">${q.score.toFixed(1)}</div>
        <${Pill} tone=${tone}>${label}<//>
      </div>
    </div>`;
  }

  function QueueList({ queue, selectedId, onSelect, showAll, onToggle }) {
    const listRef = useRef(null);
    const rows = showAll ? queue : queue.slice(0, 12);
    useFlip(listRef, rows.map((q) => q.id).join(","));         // animates only when the order changes
    return html`<div className="queue-wrap">
      <div className="flip-list" ref=${listRef}>
        ${rows.map((q) => html`<${HouseholdCard} key=${q.id} q=${q} selected=${q.id === selectedId} onSelect=${onSelect} />`)}
      </div>
      ${queue.length > 12
        ? html`<button className="btn" onClick=${onToggle}>${showAll ? "Show the top 12" : "Show all " + queue.length}</button>`
        : null}
    </div>`;
  }

  /* ---------------------------------------------------------------- the detail sidebar */
  function DetailPanel({ q, candidates, onClose, onDispatch, onMarkSafe }) {
    if (!q) return null;
    const [label, tone] = STATUS[q.status] || [q.status, "muted"];
    const nearest = candidates.find((c) => c.eligible);
    const f = q.factors;
    return html`<aside className="detail" aria-label="Household details">
      <div className="detail-head">
        <div>
          <h2>${q.name}${q.age ? ", " + q.age : ""}</h2>
          <div className="muted">${shortWard(q.ward_name)}</div>
        </div>
        <button className="icon-btn" aria-label="Close details" onClick=${onClose}><${Icon} name="close" /></button>
      </div>

      <div className="detail-status">
        <${Pill} tone=${tone}>${label}<//>
        <span className="score-big">${q.score.toFixed(1)}</span>
      </div>
      <div className="chips">${q.reason.split(" · ").map((r, i) => html`<span key=${i} className="chip">${r}</span>`)}</div>

      <section>
        <h3>Why this rank</h3>
        <div className="factors">
          <div className="factor" title="Vulnerability"><b>${f.V}</b><span>need</span></div>
          <div className="factor" title="Ward risk"><b>${f.R}</b><span>ward risk</span></div>
          <div className="factor" title="Time silent"><b>${f.T}</b><span>silence</span></div>
          <div className="factor" title="Effect of their reply"><b>${f.reply}</b><span>reply</span></div>
        </div>
      </section>

      <section>
        <h3>Household</h3>
        <dl className="kv">
          <dt>Address</dt><dd>${q.address || "none"}${q.landmark ? html`<br /><span className="muted">${q.landmark}</span>` : null}</dd>
          <dt>Needs</dt><dd>${q.flags.length ? q.flags.map(words).join(", ") : "none recorded"}</dd>
          <dt>Phone</dt><dd>${q.phone ? html`<a href=${phoneHref(q.phone)}>${q.phone}</a>` : "none"}${q.is_simulated ? "" : " (real)"}</dd>
          <dt>Buddy</dt><dd>${q.buddy_name || "none"}${q.buddy_verdict ? html`<br /><span className="muted">said: ${words(q.buddy_verdict).toLowerCase()}</span>` : null}</dd>
        </dl>
      </section>

      <section>
        <h3>Send a volunteer</h3>
        ${q.status === "CLOSED" ? html`<div className="note">This household is closed.</div>` : null}
        ${q.status === "DISPATCHED" ? html`<div className="note">A volunteer is on the way. See Tasks.</div>` : null}
        ${q.status === "ESCALATED" ? html`<div className="note warn">The volunteer could not go. Choose someone else.</div>` : null}
        ${q.status !== "CLOSED" && q.status !== "DISPATCHED" ? candidates.map((c) => html`
          <div key=${c.id} className="cand">
            <div className="who">
              <b>${c.name}</b>
              <span>${c.distance_km} km away · ${c.is_simulated ? "simulated" : "real phone"}${c.busy ? " · on a task" : ""}${c.declined ? " · could not go earlier" : ""}</span>
            </div>
            <button className=${"btn btn-sm " + (c === nearest ? "btn-primary" : "")} disabled=${c.busy || !c.available}
              onClick=${() => onDispatch(q, c)}>${c === nearest ? "Dispatch nearest" : "Dispatch"}</button>
          </div>`) : null}
      </section>

      <div className="detail-actions">
        ${q.status !== "CLOSED" ? html`<button className="btn" onClick=${() => onMarkSafe(q)}><${Icon} name="check" size=${16} /> Mark safe (verified)<//>` : null}
        ${q.token && q.buddy_name ? html`<a className="btn" href=${"/b/" + q.token} target="_blank" rel="noopener">Open buddy page</a>` : null}
      </div>
    </aside>`;
  }

  Object.assign(RG, { WardCards, QueueList, DetailPanel });
})();
