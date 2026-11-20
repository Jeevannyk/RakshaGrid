/* The coordinator app: a left sidebar for navigation, the page in the middle, and a detail sidebar on the
   right when a household is selected. All data comes from the hub's API and refreshes every few seconds. */
(function () {
  const { useState, useEffect } = React;
  const { html, api, usePoll, shortWard, Icon, Pill, Toast, WardCards, QueueList, DetailPanel, MapCard, TasksPage, MessagesPage, ControlsPage, SimulationPage } = RG;

  const PAGES = [
    ["dashboard", "Dashboard", "dashboard"],
    ["tasks", "Volunteer tasks", "tasks"],
    ["messages", "Messages", "messages"],
    ["simulation", "Simulation", "chart"],
    ["controls", "Controls", "controls"],
  ];
  const TITLES = { dashboard: "Dashboard", tasks: "Volunteer tasks", messages: "Messages", simulation: "Simulation", controls: "Controls" };
  const pageFromHash = () => { const h = location.hash.slice(1); return h === "demo" ? "controls" : h === "overview" ? "dashboard" : h in TITLES ? h : "dashboard"; };   // #demo and #overview links keep working

  function Sidebar({ page, setPage, openTasks, overdue, status }) {
    return html`<nav className="sidebar" aria-label="Main">
      <div className="brand"><div className="brand-mark">R</div><span>RakshaGrid</span></div>
      <div className="nav">
        ${PAGES.map(([id, label, icon]) => html`
          <button key=${id} className=${page === id ? "active" : ""} onClick=${() => setPage(id)} aria-current=${page === id ? "page" : undefined}>
            <${Icon} name=${icon} /><span className="label">${label}</span>
            ${id === "tasks" && openTasks ? html`<span className=${"badge" + (overdue ? " warn" : "")}>${openTasks}</span>` : null}
          </button>`)}
      </div>
      <div className="side-foot" title=${status.detail}>
        <div className=${"status " + status.tone}><i className="dot"></i><span>${status.label}</span></div>
        <div className="small">${status.hint}</div>
      </div>
    </nav>`;
  }

  function CoordinatorApp() {
    const [page, setPageState] = useState(pageFromHash);
    const setPage = (p) => { location.hash = p; setPageState(p); };
    useEffect(() => {
      const onHash = () => setPageState(pageFromHash());
      window.addEventListener("hashchange", onHash);
      return () => window.removeEventListener("hashchange", onHash);
    }, []);

    const [queueData, reloadQueue] = usePoll(() => api.get("/api/queue"), 2000);
    const [tasks, reloadTasks] = usePoll(() => api.get("/api/tasks"), 2000, []);
    const [messages, reloadMessages] = usePoll(() => api.get("/api/messages?limit=100"), 2000, []);
    const [health, reloadHealth] = usePoll(() => api.get("/api/health"), 5000);
    const [realInfo, reloadReal] = usePoll(() => api.get("/api/real-recipients"), 15000);
    const [replay, reloadReplay] = usePoll(() => api.get("/api/sim/replay"), 2000);
    const [gwActivity, reloadActivity] = usePoll(() => api.get("/api/gateway/activity?limit=8"), 2000, []);
    const [auto, reloadAuto] = usePoll(() => api.get("/api/autoassign"), 1000);          // 1 s, so the countdown ticks
    const reloadAll = () => Promise.all([reloadQueue(), reloadTasks(), reloadMessages(), reloadHealth(), reloadReal(), reloadReplay(), reloadActivity(), reloadAuto()]);

    const [registry, setRegistry] = useState({ households: null, volunteers: null });
    useEffect(() => {
      Promise.all([api.get("/api/households"), api.get("/api/volunteers")])
        .then(([households, volunteers]) => setRegistry({ households, volunteers })).catch(() => {});
    }, []);

    /* selection and who could be sent */
    const [selectedId, setSelectedId] = useState(null);
    const [showAll, setShowAll] = useState(false);
    const [candidates, setCandidates] = useState([]);
    const selected = queueData && selectedId ? queueData.queue.find((q) => q.id === selectedId) || null : null;
    const taskKey = JSON.stringify(tasks.map((t) => [t.id, t.status]));
    useEffect(() => { if (selectedId && queueData && !selected) setSelectedId(null); }, [selected, queueData]);   // closed households leave the queue
    useEffect(() => {
      if (!selectedId) { setCandidates([]); return; }
      let live = true;
      api.get("/api/dispatch/candidates?household_id=" + encodeURIComponent(selectedId))
        .then((c) => { if (live) setCandidates(c); }).catch(() => { if (live) setCandidates([]); });
      return () => { live = false; };
    }, [selectedId, taskKey]);
    const select = (id) => setSelectedId((cur) => (cur === id ? null : id));

    /* one line of feedback, gone after a few seconds */
    const [toast, setToast] = useState(null);
    useEffect(() => {
      if (!toast) return;
      const t = setTimeout(() => setToast(null), 6000);
      return () => clearTimeout(t);
    }, [toast]);

    async function act(path, body, okText) {
      try {
        const r = await api.post(path, body);
        const failed = r && r.notified === false;
        if (failed) setToast({ tone: "bad", text: `${okText}, but the SMS failed: ${r.notice.error}. Use Resend SMS when the gateway is back.` });
        else if (r && r.failed) setToast({ tone: "bad", text: `${okText}, but ${r.failed} message(s) failed: ${r.first_error}` });
        else if (okText) setToast({ tone: "ok", text: okText });
      } catch (err) {
        setToast({ tone: "bad", text: err.message });
      }
      reloadAll();
    }

    const live = !!health && health.backend === "gateway";

    /* automatic assignment is on by default; turning it back ON after a Stop asks first */
    async function setAuto(changes) {
      if (changes.enabled === true) {
        if (!confirm(`Turn automatic volunteer assignment back on?\n\nWhen a ward goes Critical, or a home is silent or asks for help, the nearest free volunteer is sent, most urgent first, after a ${auto ? auto.delay_s : 5} second warning. A volunteer who does not reply YES within ${auto ? auto.ack_timeout_min : 5} minutes is skipped.\n\nReal phones are never automatic, so this sends no real SMS.`)) return;
      }
      try {
        await api.put("/api/autoassign", changes);
        if (changes.enabled !== undefined) setToast({ tone: "ok", text: changes.enabled ? "Auto-assign is on" : "Auto-assign is off" });
      } catch (err) { setToast({ tone: "bad", text: err.message }); }
      reloadAuto(); reloadTasks();
    }
    /* Send now: skip the countdown and make the pending assignments immediately */
    async function sendAutoNow() {
      try {
        const r = await api.post("/api/autoassign/send-now", {});
        setToast({ tone: r.sent ? "ok" : "bad", text: r.sent ? `Sent ${r.sent} assignment${r.sent === 1 ? "" : "s"} now` : "Nothing to send right now" });
      } catch (err) { setToast({ tone: "bad", text: err.message }); }
      reloadAuto(); reloadTasks(); reloadQueue();
    }

    const smsNote = (volunteer) => (live && !volunteer.is_simulated ? "This sends 1 real SMS to a real phone." : "No real SMS is sent (simulated).");

    const dispatchTo = (q, c) => {
      if (!confirm(`Dispatch ${c.name} (${c.distance_km} km away) to ${q.name}?\n\n${smsNote(c)}`)) return;
      act("/api/dispatch", { household_id: q.id, volunteer_id: c.id }, `Dispatched ${c.name} to ${q.name}`);
    };
    const markSafe = (q) => {
      if (confirm(`Mark ${q.name} as verified safe? This removes them from the queue.`)) act(`/api/households/${q.id}/mark-safe`, {}, `${q.name} marked safe`);
    };
    const reassign = (t) => {
      if (confirm(`Take Task ${t.id} from ${t.volunteer.name} and send it to the next nearest volunteer?\n\nThis may send 1 real SMS.`))
        act(`/api/tasks/${t.id}/reassign`, {}, `Task ${t.id} reassigned`);
    };
    const markDone = (t) => { if (confirm(`Record Task ${t.id} as DONE?`)) act(`/api/tasks/${t.id}/done`, {}, `Task ${t.id} marked done`); };
    const resend = (t) => {
      if (confirm(`Send the task SMS to ${t.volunteer.name} again?\n\nThis uses 1 real SMS.`)) act(`/api/tasks/${t.id}/resend`, {}, `Task ${t.id} SMS resent`);
    };
    const switchMode = () => {
      if (!live && !confirm(`Turn on real SMS?

Alerts, tasks and messages you confirm will go to real phones. Real SMS used today: ${health ? health.sms_used_24h + "/" + health.sms_limit : "unknown"}.`)) return;
      act("/api/config/backend", { backend: live ? "simulator" : "gateway" }, live ? "Practice mode: nothing real is sent" : "Real SMS is on");
    };
    const sendReal = () => {
      const names = realInfo.recipients.map((r) => `${r.name} (${r.id})`).join("\n");
      const used = health ? `Real SMS used (24 h): ${health.sms_used_24h}/${health.sms_limit}.` : "";
      if (!confirm(`Send the saved message to ${realInfo.recipients.length} real phone(s)?\n\n${names}\n\n"${realInfo.message}"\n\nThis uses ${realInfo.sms_parts_needed} real SMS. ${used}`)) return;
      act("/api/sms/send-real", {}, "Saved message sent to the real phones");
    };

    /* Phase 4: the ward alert, the re-ping, and handing a ward back to the risk engine. Each asks first. */
    const alertWard = async (w) => {
      let pre;
      try { pre = await api.get(`/api/wards/${w.id}/alert-preview`); }
      catch (err) { setToast({ tone: "bad", text: err.message }); return; }
      const sms = pre.real_phones.length
        ? `This sends ${pre.sms_parts} real SMS to: ${pre.real_phones.map((h) => h.name).join(", ")}. Real SMS used (24 h): ${pre.sms_used_24h}/${pre.sms_limit}.` +
          (pre.over_limit ? "\n\nWARNING: that is over the daily limit, so the real phone will NOT get the alert." : "")
        : "No real SMS is sent (the homes are simulated, or practice mode is on).";
      if (!confirm(`Send this flood alert to ${pre.households} households in ${shortWard(pre.ward_name)}?\n\n"${pre.text}"\n\n${sms}`)) return;
      act(`/api/wards/${w.id}/alert`, {}, `Alert sent to ${shortWard(w.name)}`);
    };
    const repingWard = (w) => {
      const sms = live ? "This may send real SMS if a real phone is among them." : "No real SMS is sent (practice mode).";
      if (!confirm(`Send the alert again to the ${w.reping_due} homes in ${shortWard(w.name)} that have not replied?\n\n${sms}`)) return;
      act(`/api/wards/${w.id}/reping`, {}, `Alert re-sent to ${w.reping_due} homes`);
    };
    const autoWard = (w) => act(`/api/wards/${w.id}/auto`, {}, `${shortWard(w.name)} is back on automatic`);

    const blind = live && !!health && !!health.hub_can_send && !health.hub_can_send.can_send;

    /* the one status line in the sidebar: only what the coordinator needs to know */
    const status = !health ? { label: "Connecting…", tone: "", hint: "", detail: "Waiting for the hub" }
      : !live ? { label: "Practice mode", tone: "warn", hint: "Nothing real is sent", detail: "Simulated SMS only" }
      : blind ? { label: "Hub can't send", tone: "bad", hint: health.hub_can_send.problem, detail: health.hub_can_send.problem }
      : health.gateway.ok ? { label: "Live", tone: "ok", hint: "SMS gateway connected", detail: `SMS gateway connected. Real SMS used (24 h): ${health.sms_used_24h}/${health.sms_limit}` }
      : { label: "SMS offline", tone: "bad", hint: "Gateway not reachable", detail: health.gateway.detail };

    const openTasks = tasks.filter((t) => t.status === "open").length;
    const overdue = tasks.some((t) => t.status === "open" && t.overdue);
    const scale = queueData ? queueData.clock.scale : 1;

    return html`<div className="app">
      <${Sidebar} page=${page} setPage=${setPage} openTasks=${openTasks} overdue=${overdue} status=${status} />

      <main className="main">
        <header className="page-head">
          <h1>${TITLES[page]}</h1>
          ${scale !== 1 ? html`<${Pill} tone="warn">Demo clock ×${scale}<//>` : null}
        </header>

        <div hidden=${page !== "dashboard"}>
          ${blind ? html`<div className="hub-banner" role="alert"><b>HUB CAN'T SEND</b> ${health.hub_can_send.problem}.
            Homes may look silent only because the hub cannot reach them, so no ward is being flagged unreachable until this is fixed.</div>` : null}
          <${WardCards} data=${queueData} onAlert=${alertWard} onReping=${repingWard} onAuto=${autoWard} />
          <div className="split">
            <section className="card queue-card">
              <div className="card-head"><h2>Who to help first</h2><span className="muted">most urgent at the top</span></div>
              ${queueData
                ? html`<${QueueList} queue=${queueData.queue} selectedId=${selectedId} onSelect=${select}
                    showAll=${showAll} onToggle=${() => setShowAll((v) => !v)} />`
                : html`<div className="empty">Loading…</div>`}
            </section>
            <${MapCard} households=${registry.households} volunteers=${registry.volunteers}
              queue=${queueData ? queueData.queue : null} selectedId=${selectedId} onSelect=${select} visible=${page === "dashboard"} />
          </div>
        </div>

        ${page === "tasks" ? html`<${TasksPage} tasks=${tasks} auto=${auto} onReassign=${reassign} onDone=${markDone} onResend=${resend}
          onStop=${() => setAuto({ enabled: false })} onTurnOn=${() => setAuto({ enabled: true })} onSendNow=${sendAutoNow} />` : null}
        ${page === "simulation" ? html`<${SimulationPage} />` : null}
        ${page === "messages" ? html`<${MessagesPage} messages=${messages} activity=${gwActivity} />` : null}
        ${page === "controls" ? html`<${ControlsPage} queueData=${queueData} selected=${selected} tasks=${tasks} health=${health}
            realInfo=${realInfo} replay=${replay} auto=${auto} onSetAuto=${setAuto} onAct=${act} onSwitchMode=${switchMode} onSendReal=${sendReal} />` : null}
      </main>

      ${page === "dashboard" && selected
        ? html`<${DetailPanel} q=${selected} candidates=${candidates} onClose=${() => setSelectedId(null)}
            onDispatch=${dispatchTo} onMarkSafe=${markSafe} />` : null}

      <${Toast} toast=${toast} onClose=${() => setToast(null)} />
    </div>`;
  }

  ReactDOM.createRoot(document.getElementById("root")).render(html`<${CoordinatorApp} />`);
})();
