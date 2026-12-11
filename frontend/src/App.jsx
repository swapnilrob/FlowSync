import { useEffect, useState } from "react";
import { fmtClock, get } from "./api";
import PassengerView from "./PassengerView";
import ResultsView from "./ResultsView";
import SimulationView, { ModeBadge } from "./SimulationView";
import { usePoll } from "./usePoll";

const TABS = ["Simulation", "Passenger", "Results"];

export default function App() {
  const [tab, setTab] = useState("Simulation");
  const [route, setRoute] = useState(null);
  const poll = usePoll(() => get("/simulation/state"), 500);
  const state = poll.data;

  useEffect(() => {
    get("/routes").then(setRoute).catch(() => {});
  }, [poll.error == null]);

  const disconnected = !!poll.error;
  const progress = state ? Math.min(100, (100 * state.sim_time_s) / state.end_s) : 0;

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">Flow<span>Sync</span></div>
        <div className="sim-label" title="Every number on this dashboard comes from the simulator">SIMULATION · synthetic data</div>
        {state && (
          <>
            <ModeBadge mode={state.mode} />
            <span className="clock mono">{fmtClock(state.sim_time_s)}</span>
            <span className="badge phase">{state.phase}</span>
            <span className={`badge status-${state.status}`}>
              {state.status}{state.paused_reason ? ` · ${state.paused_reason}` : ""}
            </span>
            <span className="muted small">{state.scenario} · seed {state.seed} · {state.run_id} · H = {state.headway_target_s}s</span>
          </>
        )}
        <span className="spacer" />
        <span className={`conn ${disconnected ? "down" : "up"}`}>
          {disconnected ? "● API disconnected — retrying" : `● updated ${poll.lastOk?.toLocaleTimeString() ?? "…"}`}
        </span>
      </header>
      <div className="progress"><span style={{ width: `${progress}%` }} /></div>
      <nav className="tabs">
        {TABS.map((t) => (
          <button key={t} className={t === tab ? "active" : ""} onClick={() => setTab(t)}>{t}</button>
        ))}
      </nav>
      <main>
        {disconnected && (
          <div className="alert error" role="alert">
            {poll.error.message} Start it with <code>uvicorn backend.main:app --port 8000</code>. Retrying automatically.
          </div>
        )}
        {!state && !disconnected && <p className="muted">Connecting to the simulator…</p>}
        {tab === "Simulation" && state && <SimulationView route={route} state={state} refresh={poll.refresh} />}
        {tab === "Passenger" && <PassengerView route={route} />}
        {tab === "Results" && <ResultsView />}
      </main>
      <footer>
        FlowSync prototype · WFEO Hackathon 2027 · schematic corridor inspired by Mirpur–Banani (modeled, not real geometry) ·
        decision support only, no vehicle control
      </footer>
    </div>
  );
}
