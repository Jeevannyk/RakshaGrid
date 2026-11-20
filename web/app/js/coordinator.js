/* The coordinator app: a left sidebar for navigation, the page in the middle, and a detail sidebar on the
   right when a household is selected. All data comes from the hub's API and refreshes every few seconds. */
(function () {
  const { useState, useEffect } = React;
  const { html, api, usePoll, Icon, Pill, Toast, WardCards, QueueList, DetailPanel, MapCard, TasksPage, MessagesPage, DemoPage } = RG;

  const PAGES = [
    ["overview", "Overview", "overview"],
    ["tasks", "Volunteer tasks", "tasks"],
    ["messages", "Messages", "messages"],
    ["demo", "Demo controls", "demo"],
  ];
  const TITLES = { overview: "Overview", tasks: "Volunteer tasks", messages: "Messages", demo: "Demo controls" };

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
    const [page, setPageState] = useState(() => (location.hash.slice(1) in TITLES ? location.hash.slice(1) : "overview"));
    const setPage = (p) => { location.hash = p; setPageState(p); };
    useEffect(() => {
      const onHash = () => { const h = location.hash.slice(1); if (h in TITLES) setPageState(h); };
      window.addEventListener("hashchange", onHash);
      return () => window.removeEventListener("hashchange", onHash);
    }, []);

    const [queueData, reloadQueue] = usePoll(() => api.get("/api/queue"), 2000);
    const [tasks, reloadTasks] = usePoll(() => api.get("/api/tasks"), 2000, []);
    const [messages, reloadMessages] = usePoll(() => api.get("/api/messages?limit=100"), 2000, []);
    const [health, reloadHealth] = usePoll(() => api.get("/api/health"), 5000);
    const [realInfo, reloadReal] = usePoll(() => api.get("/api/real-recipients"), 15000);
    const reloadAll = () => Promise.all([reloadQueue(), reloadTasks(), reloadMessages(), reloadHealth(), reloadReal()]);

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
        else if (okText) setToast({ tone: "ok", text: okText });
      } catch (err) {
        setToast({ tone: "bad", text: err.message });
      }
      reloadAll();
    }

    const live = !!health && health.backend === "gateway";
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
    const switchMode = () => act("/api/config/backend", { backend: live ? "simulator" : "gateway" }, live ? "Practice mode: nothing real is sent" : "Real SMS is on");
    const sendReal = () => {
      const names = realInfo.recipients.map((r) => `${r.name} (${r.id})`).join("\n");
      const used = health ? `Real SMS used (24 h): ${health.sms_used_24h}/${health.sms_limit}.` : "";
      if (!confirm(`Send the saved message to ${realInfo.recipients.length} real phone(s)?\n\n${names}\n\n"${realInfo.message}"\n\nThis uses ${realInfo.sms_parts_needed} real SMS. ${used}`)) return;
      act("/api/sms/send-real", {}, "Saved message sent to the real phones");
    };

    /* the one status line in the sidebar: only what the coordinator needs to know */
    const status = !health ? { label: "Connecting…", tone: "", hint: "", detail: "Waiting for the hub" }
      : !live ? { label: "Practice mode", tone: "warn", hint: "Nothing real is sent", detail: "Simulated SMS only" }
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

        <div hidden=${page !== "overview"}>
          <${WardCards} data=${queueData} />
          <div className="split">
            <section className="card queue-card">
              <div className="card-head"><h2>Who to help first</h2><span className="muted">most urgent at the top</span></div>
              ${queueData
                ? html`<${QueueList} queue=${queueData.queue} selectedId=${selectedId} onSelect=${select}
                    showAll=${showAll} onToggle=${() => setShowAll((v) => !v)} />`
                : html`<div className="empty">Loading…</div>`}
            </section>
            <${MapCard} households=${registry.households} volunteers=${registry.volunteers}
              queue=${queueData ? queueData.queue : null} selectedId=${selectedId} onSelect=${select} visible=${page === "overview"} />
          </div>
        </div>

        ${page === "tasks" ? html`<${TasksPage} tasks=${tasks} onReassign=${reassign} onDone=${markDone} onResend=${resend} />` : null}
        ${page === "messages" ? html`<${MessagesPage} messages=${messages} />` : null}
        ${page === "demo" ? html`<${DemoPage} queueData=${queueData} selected=${selected} tasks=${tasks} health=${health}
            realInfo=${realInfo} onAct=${act} onSwitchMode=${switchMode} onSendReal=${sendReal} />` : null}
      </main>

      ${page === "overview" && selected
        ? html`<${DetailPanel} q=${selected} candidates=${candidates} onClose=${() => setSelectedId(null)}
            onDispatch=${dispatchTo} onMarkSafe=${markSafe} />` : null}

      <${Toast} toast=${toast} onClose=${() => setToast(null)} />
    </div>`;
  }

  ReactDOM.createRoot(document.getElementById("root")).render(html`<${CoordinatorApp} />`);
})();
