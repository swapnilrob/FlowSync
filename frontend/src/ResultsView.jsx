import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ErrorBar, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { API, MODE_COLOR, MODE_LABEL, get } from "./api";

const SCEN = ["normal", "rush", "traffic", "surge", "gps", "ALL"];
const MODES = ["fixed", "headway", "flowsync"];

function chartRows(summary, metric) {
  return SCEN.filter((s) => summary.some((r) => r.scenario === s)).map((s) => {
    const row = { scenario: s === "ALL" ? "All" : s === "gps" ? "GPS outage" : s };
    for (const m of MODES) {
      const r = summary.find((x) => x.scenario === s && x.mode === m);
      row[m] = r?.[`${metric}_mean`] ?? null;
      row[`${m}_sd`] = r?.[`${metric}_sd`] ?? 0;
    }
    return row;
  });
}

function MetricChart({ summary, metric, title, unit, digits = 0 }) {
  const data = chartRows(summary, metric);
  return (
    <div className="panel">
      <h3>{title}</h3>
      <div className="chart-legend">
        {MODES.map((m) => <span key={m}><i style={{ background: MODE_COLOR[m] }} />{MODE_LABEL[m]}</span>)}
        <span className="muted">whiskers = SD across seeds · hover for values</span>
      </div>
      <ResponsiveContainer width="100%" height={260}>
        <BarChart data={data} barGap={2} margin={{ top: 18, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="#22355c" />
          <XAxis dataKey="scenario" stroke="#9fb0cf" tickLine={false} />
          <YAxis stroke="#9fb0cf" tickLine={false} axisLine={false} unit={unit} width={56}
                 tickFormatter={(v) => (v >= 10000 ? `${Math.round(v / 1000)}k` : v)} />
          <Tooltip contentStyle={{ background: "#0f1f3d", border: "1px solid #2a4170" }}
                   formatter={(v, n) => [v == null ? "N/A" : `${(+v).toFixed(digits + 1)}${unit}`, MODE_LABEL[n]]} />
          {MODES.map((m) => (
            <Bar key={m} dataKey={m} fill={MODE_COLOR[m]} radius={[4, 4, 0, 0]} isAnimationActive={false}>
              <ErrorBar dataKey={`${m}_sd`} stroke="#9fb0cf" width={3} />
            </Bar>
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function ResultsView() {
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    get("/results").then(setRes).catch((e) => setErr(e.message));
  }, []);
  if (err) return <div className="alert error">{err}</div>;
  if (!res) return <p className="muted">Loading saved benchmark…</p>;

  const p = (sc, base, k) => res.paired.find((x) => x.scenario === sc && x.baseline === base && x.metric === k);
  const fmt = (x, d = 1) => (x == null ? "N/A" : (+x).toFixed(d));
  // improvement % shown as a change: positive improvement = reduction (−)
  const chg = (x, d = 1) => (x == null ? "N/A" : x >= 0 ? `−${(+x).toFixed(d)}%` : `+${(-x).toFixed(d)}%`);
  const seedSet = res.config?.seed_set ?? "";

  return (
    <div className="results">
      <div className="panel">
        <h2>Matched benchmark: {res.n_runs} runs</h2>
        <p className="muted">
          {res.scenarios.length} scenarios × {res.seeds.length} seeds ({res.seeds[0]}–{res.seeds.at(-1)}; {seedSet}) × 3 modes.
          Every mode runs on the identical generated world (same passengers, traffic and GPS outages).
          Source: {res.source}. All data synthetic; simulation results, not field measurements.
        </p>
        <table>
          <thead>
            <tr><th>Scenario</th><th>Mean wait A / B / C</th><th>C vs A</th><th>C vs B</th><th>P95 wait C vs A</th>
              <th>Left behind C vs A</th><th>C better than A</th></tr>
          </thead>
          <tbody>
            {SCEN.filter((s) => res.summary.some((r) => r.scenario === s)).map((s) => {
              const w = (m) => res.summary.find((r) => r.scenario === s && r.mode === m)?.mean_wait_s_mean;
              const a = p(s, "fixed", "mean_wait_s"), b = p(s, "headway", "mean_wait_s");
              return (
                <tr key={s} className={s === "ALL" ? "total" : ""}>
                  <td>{s === "ALL" ? "All scenarios" : s}</td>
                  <td>{fmt(w("fixed"))} / {fmt(w("headway"))} / <b>{fmt(w("flowsync"))}</b> s</td>
                  <td className="good">{chg(a?.improvement_pct)}</td>
                  <td className="good">{chg(b?.improvement_pct)}</td>
                  <td className="good">{chg(p(s, "fixed", "p95_wait_s")?.improvement_pct)}</td>
                  <td className="good">{chg(p(s, "fixed", "left_behind_pax")?.improvement_pct, 0)}</td>
                  <td>{a?.flowsync_better_in ?? "N/A"} seeds</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="small muted">Improvement = (baseline − FlowSync) / baseline. 95% paired confidence intervals are in the CSV.
          <a className="dl" href={`${API}/results/raw.csv`} download> ⬇ Download raw_results.csv</a></p>
      </div>
      <div className="charts">
        <MetricChart summary={res.summary} metric="mean_wait_s" title="Average waiting time" unit="s" />
        <MetricChart summary={res.summary} metric="p95_wait_s" title="95th-percentile waiting time" unit="s" />
        <MetricChart summary={res.summary} metric="headway_cv" title="Bunching (headway CV, lower is better)" unit="" digits={2} />
        <MetricChart summary={res.summary} metric="holding_delay_pax_s" title="Trade-off: onboard holding delay (passenger-seconds per run)" unit="" />
      </div>
      <div className="panel">
        <h3>Trade-offs and limitations</h3>
        <ul>
          <li>FlowSync holds buses more often than headway control; riders already on board pay that delay
            (chart above). Net door-to-door journey time improves by only {fmt(p("ALL", "fixed", "mean_journey_s")?.improvement_pct)}%.
            The main gains are reliability and fairness: shorter worst-case waits and fewer people left behind.</li>
          <li>Synthetic corridor, demand and traffic, not calibrated to field data. No fuel or emissions savings are claimed.</li>
          <li>Holding is the only control action. Benefits depend on crews following approved holds.</li>
        </ul>
      </div>
    </div>
  );
}
