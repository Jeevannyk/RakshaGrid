/* The printable visit list for a ward whose phones are not answering. It comes from the registry alone, so it
   works with every phone silent and no internet. Opened from /visit-list/<ward id>. Text goes in as React children. */
(function () {
  const { html, api, usePoll, words, clock, shortWard } = RG;
  const wardId = decodeURIComponent(location.pathname.split("/").filter(Boolean).pop());

  function VisitList() {
    const [data] = usePoll(() => api.get("/api/visit-list?ward_id=" + encodeURIComponent(wardId)).catch(() => ({ missing: true })), 5000);
    if (!data) return html`<div className="visit"><p className="muted">Loading…</p></div>`;
    if (data.missing) return html`<div className="visit"><p>This ward was not found.</p></div>`;
    const { ward, households } = data;
    return html`<div className="visit">
      <header className="visit-head">
        <div>
          <h1>Visit list · ${shortWard(ward.name)}</h1>
          <p className="muted">
            ${ward.unreachable ? "The phones in this ward are not answering. " : ""}Start at number 1 and work down.
            Prepared from the registry at ${clock(data.generated_hub_time)}. Rank shows who is most at risk, not who called first.
          </p>
        </div>
        <button className="btn btn-primary no-print" onClick=${() => window.print()}>Print</button>
      </header>

      <table className="visit-table">
        <thead>
          <tr><th>#</th><th>Household</th><th>Needs</th><th>Address</th><th>Phone</th><th>Buddy</th><th>Why</th><th>Visited</th></tr>
        </thead>
        <tbody>
          ${households.map((h) => html`<tr key=${h.id}>
            <td><b>${h.rank}</b></td>
            <td><b>${h.name}</b>${h.age ? ", " + h.age : ""}<div className="muted">${h.id}</div></td>
            <td>${h.flags.length ? h.flags.map(words).join(", ") : "none recorded"}</td>
            <td>${h.address || ""}${h.landmark ? html`<div className="muted">${h.landmark}</div>` : null}</td>
            <td>${h.phone || ""}</td>
            <td>${h.buddy || "none"}</td>
            <td>${h.reason}</td>
            <td><span className="tick-box"></span></td>
          </tr>`)}
        </tbody>
      </table>
    </div>`;
  }

  ReactDOM.createRoot(document.getElementById("root")).render(html`<${VisitList} />`);
})();
