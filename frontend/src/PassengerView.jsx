import { useState } from "react";
import { get } from "./api";
import { usePoll } from "./usePoll";

export default function PassengerView({ route }) {
  const [stop, setStop] = useState("S04");
  const { data, error } = usePoll(() => get(`/passenger/eta?stop_id=${stop}`), 2000, [stop]);
  return (
    <div className="passenger">
      <div className="panel phone">
        <h2>Next buses</h2>
        <label>Your stop
          <select value={stop} onChange={(e) => setStop(e.target.value)}>
            {(route?.stops ?? []).map((s) => <option key={s.stop_id} value={s.stop_id}>{s.stop_id} · {s.name}</option>)}
          </select>
        </label>
        {error && <div className="alert error">{error.message}</div>}
        {!data && !error && <p className="muted">Loading…</p>}
        {data && (
          <>
            {data.notice && <div className="alert warn">{data.notice}</div>}
            {data.next.map((b, i) => {
              const load = b.occupancy / b.capacity;
              const crowd = load >= 0.9 ? "Full" : load >= 0.6 ? "Busy" : "Seats likely";
              return (
                <div key={b.bus_id} className={`eta ${b.stale ? "stale" : ""}`}>
                  <div className="eta-min">{b.eta_s < 30 ? "Now" : `${Math.round(b.eta_s / 60)} min`}</div>
                  <div className="eta-body">
                    <div><b>{i === 0 ? "Next" : "Then"}: {b.bus_id}</b>{b.stale && " · estimate (no live GPS)"}</div>
                    <div className="loadbar" aria-label={`${crowd}, ${b.occupancy} of ${b.capacity}`}>
                      <span style={{ width: `${Math.min(100, load * 100)}%` }} className={load >= 0.9 ? "full" : ""} />
                    </div>
                    <div className="muted small">{crowd} · {b.occupancy}/{b.capacity} on board</div>
                  </div>
                </div>
              );
            })}
            <p className="muted small">{data.queue_count} people waiting here · data: SIMULATION</p>
          </>
        )}
      </div>
      <div className="panel">
        <h3>About this view</h3>
        <p>The passenger view shows the two nearest buses for a stop, using the same observed GPS data the
          dispatcher sees. When a bus's GPS is out of date the time is shown as an estimate, never as a
          live position. It works on low-end phones and needs only a small amount of data.</p>
      </div>
    </div>
  );
}
