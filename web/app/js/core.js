/* Shared pieces for the React front end: the template helper, API calls, polling, the queue's
   re-order animation, and a few small UI atoms. React and htm are loaded from local files
   (web/vendor), so nothing here needs the internet or a build step. */
(function () {
  const { useState, useEffect, useLayoutEffect, useRef, useCallback } = React;
  const html = htm.bind(React.createElement);

  /* ---------------------------------------------------------------- API */
  async function request(path, options) {
    const res = await fetch(path, options);
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch (_) { /* not JSON */ }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.json();
  }
  const api = {
    get: (path) => request(path),
    post: (path, body) => request(path, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}),
    }),
    put: (path, body) => request(path, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}),
    }),
  };

  /* Calls `fetcher` now and every `ms`. Re-renders only when the answer actually changed. */
  function usePoll(fetcher, ms, initial) {
    const [data, setData] = useState(initial === undefined ? null : initial);
    const fetchRef = useRef(fetcher);
    fetchRef.current = fetcher;
    const last = useRef("");
    const reload = useCallback(async () => {
      try {
        const next = await fetchRef.current();
        const text = JSON.stringify(next);
        if (text !== last.current) { last.current = text; setData(next); }
      } catch (_) { /* the hub may be restarting: keep what we have */ }
    }, []);
    useEffect(() => {
      reload();
      const timer = setInterval(reload, ms);
      return () => clearInterval(timer);
    }, [ms, reload]);
    return [data, reload];
  }

  /* ---------------------------------------------------------------- the queue animation (FLIP)
     When the order of the list changes, each card that moved starts at its old position and slides to
     its new one. Cards that did not move, and cards that appear or disappear, change instantly. */
  function useFlip(listRef, orderKey) {
    const before = useRef(new Map());
    useLayoutEffect(() => {
      const box = listRef.current;
      if (!box) return;
      const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const now = new Map();
      const moved = [];
      for (const el of box.children) {
        const key = el.dataset.flip;
        if (!key) continue;
        const top = el.offsetTop;
        now.set(key, top);
        const was = before.current.get(key);
        if (was !== undefined && was !== top && !reduce) moved.push([el, was - top]);
      }
      before.current = now;
      if (!moved.length) return;
      for (const [el, dy] of moved) {                      // put each moved card back where it was...
        el.style.transition = "none";
        el.style.transform = `translateY(${dy}px)`;
        el.classList.add("moving");
      }
      box.getBoundingClientRect();                         // ...let the browser see that...
      requestAnimationFrame(() => {                        // ...then let it slide to the new place
        for (const [el] of moved) {
          el.style.transition = "transform 450ms cubic-bezier(.2, .8, .2, 1)";
          el.style.transform = "";
        }
      });
      const done = setTimeout(() => {
        for (const [el] of moved) { el.style.transition = ""; el.classList.remove("moving"); }
      }, 480);
      return () => clearTimeout(done);
    }, [orderKey]);
  }

  /* ---------------------------------------------------------------- small helpers and labels */
  const shortWard = (name) => (name || "").replace(/\s*\(.*\)\s*$/, "").replace(" - ", " · ");
  const words = (flag) => String(flag || "").replace(/_/g, " ");
  const clock = (ts) => (ts ? new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");
  const sortWards = (wards) => wards.slice().sort((a, b) => parseInt(String(a.id).replace(/\D/g, ""), 10) - parseInt(String(b.id).replace(/\D/g, ""), 10));
  const phoneHref = (phone) => "tel:" + String(phone || "").replace(/[^\d+]/g, "");

  const STATUS = {
    UNALERTED: ["Not alerted", "muted"], ALERTED: ["Waiting for reply", "warn"], SILENT: ["Silent", "bad"],
    REPLIED_SAFE: ["Replied safe", "ok"], REPLIED_HELP: ["Asked for help", "bad"], ESCALATED: ["Needs a volunteer", "bad"],
    DISPATCHED: ["Volunteer sent", "info"], CLOSED: ["Closed", "ok"],
  };
  /* "Waiting for reply" only once the alert was DELIVERED. Sent but not delivered is a different problem. */
  const statusOf = (q) => (q.status === "ALERTED" && q.alerted && !q.delivered ? ["Alert not delivered", "warn"] : STATUS[q.status] || [q.status, "muted"]);
  const TASK_STATUS = {
    open: ["On the way", "info"], done: ["Done", "ok"], cant: ["Could not go", "bad"],
    timeout: ["Reassigned", "muted"], cancelled: ["Cancelled", "muted"],
  };

  /* ---------------------------------------------------------------- atoms */
  const ICONS = {
    dashboard: ["M3 3h8v8H3z", "M13 3h8v5h-8z", "M13 12h8v9h-8z", "M3 15h8v6H3z"],
    overview: ["M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z", "M9 22V12h6v10"],
    tasks: ["M9 11l3 3L22 4", "M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"],
    messages: ["M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"],
    chart: ["M18 20V10", "M12 20V4", "M6 20v-6"],
    controls: ["M4 21v-7", "M4 10V3", "M12 21v-9", "M12 8V3", "M20 21v-5", "M20 12V3", "M1 14h6", "M9 8h6", "M17 16h6"],
    demo: ["M4 21v-7", "M4 10V3", "M12 21v-9", "M12 8V3", "M20 21v-5", "M20 12V3", "M1 14h6", "M9 8h6", "M17 16h6"],
    phone: ["M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"],
    close: ["M18 6L6 18", "M6 6l12 12"],
    check: ["M20 6L9 17l-5-5"],
    map: ["M1 6v16l7-4 8 4 7-4V2l-7 4-8-4-7 4z", "M8 2v16", "M16 6v16"],
  };
  function Icon({ name, size = 18 }) {
    return html`<svg width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      ${(ICONS[name] || []).map((d, i) => html`<path key=${i} d=${d} />`)}</svg>`;
  }

  const Pill = ({ tone = "", children }) => html`<span className=${"pill " + tone}>${children}</span>`;

  function Toast({ toast, onClose }) {
    if (!toast) return null;
    return html`<div className=${"toast " + (toast.tone || "")} role="status" onClick=${onClose}>
      <span>${toast.text}</span></div>`;
  }

  window.RG = { html, api, usePoll, useFlip, shortWard, words, clock, phoneHref, sortWards, statusOf, STATUS, TASK_STATUS, Icon, Pill, Toast };
})();
