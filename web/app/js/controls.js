/* The Controls page: everything you press to run a scenario or test the system, in the order you use it.
   Short labels, no explanations. Anything that spends real SMS says so. */
(function () {
  const { useState } = React;
  const { html, Pill, shortWard, sortWards } = RG;

  /* a row of mutually exclusive buttons */
  function Seg({ options, value, onPick }) {
    return html`<div className="seg">
      ${options.map(([v, label]) => html`<button key=${v} className=${value === v ? "on" : ""} onClick=${() => onPick(v)}>${label}</button>`)}
    </div>`;
  }

  function Row({ label, children }) {
    return html`<div className="ctl"><span className="ctl-label">${label}</span><div className="row">${children}</div></div>`;
  }

  function ControlsPage({ queueData, selected, tasks, health, realInfo, replay, onAct, onSwitchMode, onSendReal }) {
    const [wardPick, setWardPick] = useState("");
    const [level, setLevel] = useState("");
    const [rain, setRain] = useState("");
    const [sendTo, setSendTo] = useState("");
    const [sendText, setSendText] = useState("");

    const wards = queueData ? sortWards(queueData.wards) : [];
    const wardId = wardPick || (wards[0] ? wards[0].id : "");
    const current = wards.find((w) => w.id === wardId);
    const scale = queueData ? queueData.clock.scale : 1;
    const live = !!health && health.backend === "gateway";
    const playing = !!replay && (replay.running || replay.finished);
    const simTasks = tasks.filter((t) => t.status === "open" && t.volunteer.is_simulated);
    const quiet = (path, body) => onAct(path, body, null);                      // no toast for a button press that shows on screen
    const used = health ? health.sms_used_24h : 0;
    const limit = health ? health.sms_limit : 0;

    const reset = () => {
      if (confirm("Reset the scenario?\n\nWard states, replies, tasks and readings are cleared. Messages stay.")) onAct("/api/sim/reset", {}, "Scenario reset");
    };

    return html`<div className="controls">
      <section className="card controls-top">
        <${Row} label="SMS mode">
          <${Seg} options=${[["practice", "Practice"], ["live", "Real SMS"]]} value=${live ? "live" : "practice"}
            onPick=${(v) => { if ((v === "live") !== live) onSwitchMode(); }} />
        <//>
        ${health ? html`<div className="ctl">
          <span className="ctl-label">Real SMS today</span>
          <div className="meter-wrap"><b>${used} / ${limit}</b>
            <div className="meter"><i style=${{ width: Math.min(100, (100 * used) / Math.max(1, limit)) + "%" }}></i></div></div>
        </div>` : null}
      </section>

      <div className="demo-grid">
        <section className="card">
          <div className="card-head"><h2>Scenario</h2></div>
          <${Row} label="Ward">
            <select value=${wardId} onChange=${(e) => setWardPick(e.target.value)}>
              ${wards.map((w) => html`<option key=${w.id} value=${w.id}>${shortWard(w.name)}</option>`)}
            </select>
          <//>
          <${Row} label="Risk">
            <${Seg} options=${[["NORMAL", "Normal"], ["WATCH", "Watch"], ["CRITICAL", "Critical"]]} value=${current ? current.risk_state : ""}
              onPick=${(s) => quiet(`/api/wards/${wardId}/state`, { state: s })} />
            ${current && current.manual ? html`<button className="btn btn-sm" onClick=${() => quiet(`/api/wards/${wardId}/auto`, {})}>Auto</button>` : null}
          <//>
          <${Row} label="Time">
            <${Seg} options=${[[1, "×1"], [30, "×30"], [120, "×120"]]} value=${scale} onPick=${(s) => quiet("/api/sim/clock", { scale: s })} />
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/clock", { advance_hours: 1 })}>+1 h</button>
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/clock", { advance_hours: 2 })}>+2 h</button>
          <//>
          <${Row} label="Flood replay">
            <button className="btn btn-primary btn-sm" onClick=${() => quiet("/api/sim/replay/start", { duration_s: 60 })}>${playing ? "Play again" : "Start"}</button>
            <button className="btn btn-sm" disabled=${!playing} onClick=${() => quiet("/api/sim/replay/stop", {})}>Stop</button>
            ${playing ? html`<span className="muted">${replay.finished ? "Finished" : "Minute " + replay.scenario_min + " of 360"}</span>` : null}
          <//>
          ${playing ? html`<div className="meter"><i style=${{ width: Math.round(replay.progress * 100) + "%" }}></i></div>` : null}
          <div className="ctl-end"><button className="btn btn-sm" onClick=${reset}>Reset everything</button></div>
        </section>

        <section className="card">
          <div className="card-head"><h2>Add a reading</h2>${current ? html`<${Pill}>${shortWard(current.name)}<//>` : null}</div>
          <form className="stack" onSubmit=${(e) => {
            e.preventDefault();
            const body = { ward_id: wardId };
            if (level !== "") body.river_level_m = Number(level);
            if (rain !== "") body.rain_mm_h = Number(rain);
            onAct("/api/readings", body, "Reading added");
            setLevel(""); setRain("");
          }}>
            <input type="number" step="0.1" min="0" placeholder="River level (m)" value=${level} onChange=${(e) => setLevel(e.target.value)} />
            <input type="number" step="1" min="0" placeholder="Rain (mm per hour)" value=${rain} onChange=${(e) => setRain(e.target.value)} />
            <button className="btn" type="submit" disabled=${level === "" && rain === ""}>Add reading</button>
          </form>
        </section>

        <section className="card">
          <div className="card-head"><h2>Test replies</h2></div>
          ${selected ? html`<div className="stack">
            <div><b>${selected.name}</b> ${selected.is_simulated ? null : html`<${Pill} tone="info">real phone<//>`}</div>
            <div className="row">
              <button className="btn btn-sm" onClick=${() => quiet("/api/sim/reply", { household_id: selected.id, text: "1" })}>1 Safe</button>
              <button className="btn btn-sm" onClick=${() => quiet("/api/sim/reply", { household_id: selected.id, text: "2" })}>2 Help</button>
              <button className="btn btn-sm" onClick=${() => quiet("/api/sim/reply", { household_id: selected.id, text: "3 2" })}>3 Water</button>
            </div>
            ${selected.buddy_name ? html`<div className="row">
              <button className="btn btn-sm" onClick=${() => quiet("/api/sim/buddy-reply", { household_id: selected.id, text: "checked safe" })}>Buddy: safe</button>
              <button className="btn btn-sm" onClick=${() => quiet("/api/sim/buddy-reply", { household_id: selected.id, text: "need volunteer" })}>Buddy: needs help</button>
            </div>` : null}
          </div>` : html`<p className="muted">Select a household on the Overview.</p>`}
          ${simTasks.map((t) => html`<div key=${t.id} className="row ctl-gap">
            <span>${t.volunteer.name}</span>
            <button className="btn btn-sm btn-ok" onClick=${() => quiet("/api/sim/volunteer-reply", { volunteer_id: t.volunteer.id, text: "DONE" })}>Done</button>
            <button className="btn btn-sm" onClick=${() => quiet("/api/sim/volunteer-reply", { volunteer_id: t.volunteer.id, text: "CANT" })}>Can't</button>
          </div>`)}
        </section>

        <section className="card">
          <div className="card-head">
            <h2>SMS</h2>
            <${Pill} tone=${live ? "ok" : "warn"}>${live ? "Real" : "Practice"}<//>
          </div>
          <div className="stack">
            <div>
              <b>Saved message</b>
              <div className="muted">${realInfo && realInfo.recipients.length ? realInfo.recipients.map((r) => r.name).join(", ") : "No real phones set"}</div>
              ${realInfo && realInfo.recipients.length ? html`<div className="note">"${realInfo.message}"</div>` : null}
            </div>
            <button className="btn btn-primary" disabled=${!realInfo || !realInfo.recipients.length} onClick=${onSendReal}>Send to real phones</button>
          </div>
          <form className="stack ctl-gap" onSubmit=${(e) => { e.preventDefault(); onAct("/api/sms/send", { to: sendTo, text: sendText }, "SMS sent"); }}>
            <b>Test SMS</b>
            <input placeholder="Phone number" value=${sendTo} onChange=${(e) => setSendTo(e.target.value)} required />
            <input placeholder="Message" value=${sendText} onChange=${(e) => setSendText(e.target.value)} required />
            <button className="btn" type="submit">Send</button>
          </form>
        </section>
      </div>
    </div>`;
  }

  RG.ControlsPage = ControlsPage;
})();
