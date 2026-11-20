/* The Simulation page: how quickly are the most vulnerable homes reached under a first-come queue versus the
   RakshaGrid ranking? The model runs on the hub (backend/app/simulation.py) and uses the dashboard's own scoring.
   It is a model on a synthetic ward with stated assumptions, never a field result, and the page says so. */
(function () {
  const { useState, useEffect } = React;
  const { html, api, Seg, Pill } = RG;

  /* ---------------------------------------------------------------- the chart (plain SVG, no library) */
  const W = 640, H = 300, L = 46, R = 16, T = 16, B = 42;
  const x = (m) => L + ((W - L - R) * m) / 180;
  const y = (p) => T + (H - T - B) * (1 - p / 100);
  const line = (xs, ys) => xs.map((m, i) => `${i ? "L" : "M"}${x(m).toFixed(1)},${y(ys[i]).toFixed(1)}`).join(" ");
  function band(xs, lo, hi) {                                   // the 10th to 90th percentile across runs
    let d = xs.map((m, i) => `${i ? "L" : "M"}${x(m).toFixed(1)},${y(hi[i]).toFixed(1)}`).join(" ");
    for (let i = xs.length - 1; i >= 0; i--) d += ` L${x(xs[i]).toFixed(1)},${y(lo[i]).toFixed(1)}`;
    return d + " Z";
  }

  function Chart({ result }) {
    const m = result.minutes;
    return html`<svg viewBox=${"0 0 " + W + " " + H} className="sim-chart" role="img"
        aria-label="Share of high-vulnerability homes reached over time, first-come versus RakshaGrid">
      ${[0, 25, 50, 75, 100].map((p) => html`<g key=${p}>
        <line x1=${L} x2=${W - R} y1=${y(p)} y2=${y(p)} className="grid" />
        <text x=${L - 8} y=${y(p) + 4} textAnchor="end">${p}%</text>
      </g>`)}
      ${[0, 30, 60, 90, 120, 150, 180].map((mm) => html`<text key=${mm} x=${x(mm)} y=${H - B + 18} textAnchor="middle">${mm}</text>`)}
      <text x=${(L + W - R) / 2} y=${H - 6} textAnchor="middle">minutes after the alert</text>
      <line x1=${x(60)} x2=${x(60)} y1=${T} y2=${H - B} className="hour" />
      <text x=${x(60) + 6} y=${T + 12}>1 hour</text>
      <path d=${band(m, result.first_come.low, result.first_come.high)} className="band fc" />
      <path d=${band(m, result.ranked.low, result.ranked.high)} className="band rk" />
      <path d=${line(m, result.first_come.mean)} className="ln fc" />
      <path d=${line(m, result.ranked.mean)} className="ln rk" />
    </svg>`;
  }

  /* ---------------------------------------------------------------- the view (pure: result in, markup out) */
  function Headline({ at, label }) {
    const a = at.first_come, b = at.ranked;
    return html`<div className="cmp">
      <div className="cmp-label">${label}</div>
      <div className="cmp-row">
        <div className="cmp-side fc"><b>${a.toFixed(0)}%</b><span>First-come queue</span></div>
        <div className="cmp-side rk"><b>${b.toFixed(0)}%</b><span>RakshaGrid ranking</span></div>
      </div>
      ${a > 0 ? html`<div className="cmp-x">${(b / a).toFixed(1)}× as many reached</div>` : null}
    </div>`;
  }

  function SimulationView({ result, busy, error, opts, setOpts, onNewDraw }) {
    const set = (k) => (v) => setOpts({ ...opts, [k]: v, seed: 26 });
    return html`<div className="sim">
      <section className="card sim-top">
        <div className="sim-head">
          <div>
            <h2>Who gets reached first?</h2>
            <p className="muted">Share of high-vulnerability homes that need help and are reached, in a ward of ${opts.homes} homes.</p>
          </div>
          <${Pill} tone="warn">Simulation, synthetic ward<//>
        </div>
        <div className="sim-controls">
          <${Seg} options=${[[100, "100 homes"], [200, "200 homes"], [400, "400 homes"]]} value=${opts.homes} onPick=${set("homes")} />
          <${Seg} options=${[[5, "5 volunteers"], [10, "10 volunteers"], [20, "20 volunteers"]]} value=${opts.volunteers} onPick=${set("volunteers")} />
          <${Seg} options=${[[1, "Vulnerable people call less"], [0, "Everyone calls equally"]]} value=${opts.gap} onPick=${set("gap")} />
          <button className="btn btn-sm" onClick=${onNewDraw} disabled=${busy}>New random draw</button>
        </div>
      </section>

      ${error ? html`<div className="hub-banner" role="alert">${error}</div>` : null}
      ${!result ? html`<div className="card empty">${busy ? "Running 20 simulated floods…" : "No result yet."}</div>` : html`
        <div className=${"sim-body" + (busy ? " is-busy" : "")}>
          <div className="sim-cmps">
            <${Headline} at=${result.at["60"]} label="Reached within 1 hour" />
            <${Headline} at=${result.at["120"]} label="Within 2 hours" />
            <${Headline} at=${result.at["180"]} label="Within 3 hours" />
          </div>

          <section className="card">
            <div className="card-head">
              <h2>Reached over time</h2>
              <span className="legend-inline"><i className="sw fc"></i>First-come queue <i className="sw rk"></i>RakshaGrid ranking</span>
            </div>
            <${Chart} result=${result} />
            <p className="muted">Lines are the average of ${result.params.runs} simulated floods; the shaded bands are the 10th to 90th percentile (seed ${result.params.seed}).</p>
          </section>

          <section className="card">
            <div className="card-head"><h2>The cost, in the first hour</h2></div>
            <table className="sim-table">
              <thead><tr><th></th><th>Visits</th><th>To high-vulnerability homes that needed help</th><th>Wasted (home did not need help)</th></tr></thead>
              <tbody>
                <tr><th>First-come queue</th><td>${result.first_hour.first_come.visits}</td><td>${result.first_hour.first_come.to_high_need}</td><td>${result.first_hour.first_come.wasted}</td></tr>
                <tr><th>RakshaGrid ranking</th><td>${result.first_hour.ranked.visits}</td><td>${result.first_hour.ranked.to_high_need}</td><td>${result.first_hour.ranked.wasted}</td></tr>
              </tbody>
            </table>
            <p className="muted">About ${result.population.high_vulnerability_needing_help} of the ${result.population.households} homes are high-vulnerability and need help in a typical run.</p>
          </section>

          <section className="card">
            <div className="card-head"><h2>What this assumes</h2></div>
            <ul className="assume">${result.assumptions.map((a, i) => html`<li key=${i}>${a}</li>`)}</ul>
          </section>
        </div>`}
    </div>`;
  }

  /* ---------------------------------------------------------------- the page: runs the model, remembers the answer */
  function SimulationPage() {
    const [opts, setOpts] = useState({ homes: 200, volunteers: 10, gap: 1, seed: 26 });
    const key = JSON.stringify(opts);
    const [result, setResult] = useState(RG.simCache && RG.simCache.key === key ? RG.simCache.result : null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");

    useEffect(() => {
      if (RG.simCache && RG.simCache.key === key) { setResult(RG.simCache.result); return; }
      let live = true;
      setBusy(true); setError("");
      api.post("/api/simulation/compare", { homes: opts.homes, volunteers: opts.volunteers, vulnerable_call_gap: opts.gap, seed: opts.seed, runs: 20 })
        .then((r) => { RG.simCache = { key, result: r }; if (live) setResult(r); })
        .catch((e) => { if (live) setError(e.message); })
        .finally(() => { if (live) setBusy(false); });
      return () => { live = false; };
    }, [key]);

    return html`<${SimulationView} result=${result} busy=${busy} error=${error} opts=${opts} setOpts=${setOpts}
      onNewDraw=${() => setOpts({ ...opts, seed: Math.floor(Math.random() * 900000) + 100 })} />`;
  }

  Object.assign(RG, { SimulationPage, SimulationView });
})();
