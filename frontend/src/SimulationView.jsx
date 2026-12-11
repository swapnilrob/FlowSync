import { useState } from "react";
import { MODE_COLOR, MODE_LABEL, fmtClock, post } from "./api";
import RouteMap from "./RouteMap";

const SCENARIOS = ["normal", "rush", "traffic", "surge", "gps"];
const SPEEDS = [1, 5, 10, 50, 100, 200];

function Kpi({ label, value, unit, hint }) {
  return (
    <div className="kpi" title={hint}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value ?? "N/A"}{value != null && unit ? <small> {unit}</small> : null}</div>
    </div>
  );
}

function Controls({ state, act, busy }) {
  const [seed, setSeed] = useState(42);
  const [scenario, setScenario] = useState("rush");
  const [mode, setMode] = useState("flowsync");
  const [speed, setSpeed] = useState(50);
  const running = state?.status === "running";
  return (
    <div className="panel controls">
      <div className="row">
        <label>Seed <input type="number" value={seed} min={0} onChange={(e) => setSeed(+e.target.value)} /></label>
        <label>Scenario
          <select value={scenario} onChange={(e) => setScenario(e.target.value)}>
            {SCENARIOS.map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label>Mode
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            {Object.keys(MODE_LABEL).map((m) => <option key={m} value={m}>{MODE_LABEL[m]}</option>)}
          </select>
        </label>
        <button disabled={busy} onClick={() => act(() => post("/simulation/reset", { seed, scenario, mode }))}>
          ⟲ Reset run
        </button>
      </div>
      <div className="row">
        {running ? (
          <button className="primary" disabled={busy} onClick={() => act(() => post("/simulation/pause"))}>❚❚ Pause</button>
        ) : (
          <button className="primary" disabled={busy || state?.status === "finished"}
                  onClick={() => act(() => post("/simulation/start", { speed }))}>▶ Start</button>
        )}
        <label>Speed
          <select value={speed} onChange={(e) => {
            const v = +e.target.value; setSpeed(v);
            if (running) act(() => post("/simulation/start", { speed: v }));
          }}>
            {SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}
          </select>
        </label>
        <button disabled={busy || running} onClick={() => act(() => post("/simulation/step", { ticks: 12 }))}>
          +1 min
        </button>
        <span className="sep" />
        <label>Live mode switch
          <select value={state?.mode ?? "fixed"}
                  onChange={(e) => act(() => post("/simulation/mode", { mode: e.target.value }))}>
            {Object.keys(MODE_LABEL).map((m) => <option key={m} value={m}>{MODE_LABEL[m]}</option>)}
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={state?.approval_mode === "manual"}
                 onChange={(e) => act(() => post("/simulation/approval_mode",
                   { approval_mode: e.target.checked ? "manual" : "auto" }))} />
          Dispatcher approves holds
        </label>
      </div>
      <div className="row">
        <span className="muted">Live disruption:</span>
        <button className="warn" disabled={busy}
                onClick={() => act(() => post("/simulation/disruption", { kind: "traffic", duration_s: 900, segment_from: "S05", multiplier: 1.8 }))}>
          🚧 Traffic jam S05→S06 (15 min)
        </button>
        <button className="warn" disabled={busy}
                onClick={() => act(() => post("/simulation/disruption", { kind: "gps", duration_s: 600, bus_ids: ["BUS003", "BUS007"] }))}>
          📡 GPS outage BUS003 + BUS007 (10 min)
        </button>
      </div>
    </div>
  );
}

function RecCard({ rec, now, act, busy }) {
  const left = Math.max(0, rec.expires_s - now);
  return (
    <div className="rec">
      <div className="rec-head">
        <strong>Hold {rec.bus_id} for {rec.hold_s}s</strong> at {rec.stop_id}
        <span className={`badge lvl-${rec.level}`}>{rec.level}</span>
      </div>
      <div className="rec-reason">{rec.reason}</div>
      <div className="rec-meta">
        Data confidence {(rec.confidence * 100).toFixed(0)}% · expires in {left}s sim time
        {rec.predicted?.front_gap_s != null &&
          <> · gap ahead {rec.predicted.front_gap_s}s, behind {rec.predicted.rear_gap_s}s</>}
      </div>
      <div className="row">
        <button className="primary" disabled={busy}
                onClick={() => act(() => post(`/recommendations/${rec.id}/approve`))}>✓ Approve</button>
        <button disabled={busy} onClick={() => act(() => post(`/recommendations/${rec.id}/reject`))}>✕ Reject</button>
      </div>
    </div>
  );
}

export default function SimulationView({ route, state, refresh }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const act = async (fn) => {
    setBusy(true);
    setErr(null);
    try { await fn(); } catch (e) { setErr(e.message); }
    await refresh();
    setBusy(false);
  };
  const m = state?.metrics ?? {};
  const pending = state?.pending_recommendations ?? [];
  const staleBuses = (state?.buses ?? []).filter((b) => b.stale).map((b) => b.bus_id);

  return (
    <div className="sim-grid">
      <div className="left">
        <Controls state={state} act={act} busy={busy} />
        {err && <div className="alert error" role="alert">{err}</div>}
        {state?.live_modified && (
          <div className="alert info">Live demo run (mode switch or injected disruption). Not a fair benchmark —
            see the Results tab for matched comparisons.</div>
        )}
        {staleBuses.length > 0 && (
          <div className="alert warn">GPS stale for {staleBuses.join(", ")} — FlowSync will not hold these buses
            or their neighbours (local fallback).</div>
        )}
        <RouteMap route={route} state={state} />
      </div>
      <div className="right">
        <div className="panel">
          <h3>Live indicators <span className="muted small">({m.label ?? "simulation truth"})</span></h3>
          <div className="kpis">
            <Kpi label="Mean wait so far" value={m.mean_wait_s} unit="s" hint="Boarded passengers so far" />
            <Kpi label="Waiting now" value={m.waiting_count} />
            <Kpi label="On board" value={m.onboard_count} />
            <Kpi label="Trips completed" value={m.served_count} />
            <Kpi label="Headway CV" value={m.headway_cv?.toFixed(2)} hint="Lower = more even spacing" />
            <Kpi label="Left behind (events)" value={m.left_behind_events} />
            <Kpi label="Holds executed" value={m.holds} />
            <Kpi label="Data confidence" value={state ? Math.round(state.confidence * 100) : null} unit="%"
                 hint="0.7 × GPS coverage + 0.3 × count coverage" />
          </div>
        </div>
        <div className="panel">
          <h3>Dispatcher recommendations {pending.length > 0 && <span className="badge amber">{pending.length} pending</span>}</h3>
          {state?.paused_reason === "awaiting approval" &&
            <div className="alert warn">Simulation paused for your decision.</div>}
          {pending.length === 0 ? (
            <p className="muted">
              {state?.mode === "fixed" ? "Fixed schedule mode makes no recommendations."
                : state?.approval_mode === "auto" ? "Auto-approval is on: safe holds are applied automatically."
                : "No pending recommendations."}
            </p>
          ) : pending.map((r) => <RecCard key={r.id} rec={r} now={state.sim_time_s} act={act} busy={busy} />)}
        </div>
        <div className="panel log">
          <h3>Why? — controller decisions</h3>
          {(state?.decisions ?? []).slice().reverse().map((d, i) => (
            <div key={i} className={`logline ${d.hold_s > 0 ? "hold" : ""}`}>
              <span className="mono">{fmtClock(d.t)}</span> {d.bus_id} @ S{String(d.stop + 1).padStart(2, "0")}:{" "}
              {d.hold_s > 0 ? <b>hold {d.hold_s}s</b> : "no hold"} — {d.reason}
            </div>
          ))}
          {!(state?.decisions ?? []).length && <p className="muted">No decisions yet.</p>}
          <h3>Event log</h3>
          {(state?.log ?? []).slice().reverse().map((l, i) => (
            <div key={i} className="logline"><span className="mono">{fmtClock(l.t)}</span> {l.event}</div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function ModeBadge({ mode }) {
  return <span className="badge" style={{ background: MODE_COLOR[mode] }}>{MODE_LABEL[mode] ?? mode}</span>;
}
