// Schematic SVG route map. Positions come ONLY from observed telemetry in the
// API snapshot. Fresh buses glide between snapshots; stale buses are frozen at
// their last observed point and drawn dashed with "?".
const W = 820, H = 600, PAD = 60;

function stopXY(s) {
  return [PAD + s.x * (W - 2 * PAD), PAD + s.y * (H - 2 * PAD)];
}

function busXY(bus, stops) {
  const n = stops.length;
  const a = stopXY(stops[bus.segment_index]);
  if (bus.at_stop) return { xy: a, atStop: true };
  const b = stopXY(stops[(bus.segment_index + 1) % n]);
  const p = bus.progress;
  return { xy: [a[0] + (b[0] - a[0]) * p, a[1] + (b[1] - a[1]) * p], atStop: false };
}

export default function RouteMap({ route, state }) {
  if (!route || !state) return <div className="panel map-empty">Loading route…</div>;
  const stops = route.stops;
  const queues = Object.fromEntries(state.stops.map((s) => [s.stop_id, s.queue_count]));
  const cx = W / 2, cy = H / 2;
  const loop = stops.map((s) => stopXY(s).join(",")).join(" ");

  // spread buses waiting at the same stop so they do not overlap
  const atStopCount = {};
  const placed = state.buses.map((b) => {
    const { xy, atStop } = busXY(b, stops);
    let [x, y] = xy;
    if (atStop) {
      const k = (atStopCount[b.segment_index] = (atStopCount[b.segment_index] || 0) + 1) - 1;
      const dx = cx - x, dy = cy - y, len = Math.hypot(dx, dy) || 1;
      x += (dx / len) * (22 + 20 * k);
      y += (dy / len) * (22 + 20 * k);
    }
    return { ...b, x, y };
  });

  return (
    <div className="panel map">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Schematic route map with buses and stop queues">
        <polygon points={loop} className="route-line" />
        {stops.map((s) => {
          const [x, y] = stopXY(s);
          const q = queues[s.stop_id] ?? 0;
          const dx = x - cx, dy = y - cy, len = Math.hypot(dx, dy) || 1;
          const lx = x + (dx / len) * 34, ly = y + (dy / len) * 34;
          const barH = Math.min(60, q * 2);
          return (
            <g key={s.stop_id}>
              {s.control_point ? (
                <rect x={x - 9} y={y - 9} width={18} height={18} transform={`rotate(45 ${x} ${y})`}
                      className="stop control" />
              ) : (
                <circle cx={x} cy={y} r={7} className="stop" />
              )}
              <text x={lx} y={ly} className="stop-label" textAnchor={dx < -5 ? "end" : dx > 5 ? "start" : "middle"}>
                {s.stop_id} {s.name.replace(" (modeled)", "")}
              </text>
              <text x={lx} y={ly + 14} className={`queue-label ${q >= 15 ? "warn" : ""}`}
                    textAnchor={dx < -5 ? "end" : dx > 5 ? "start" : "middle"}>
                {q} waiting
              </text>
              <rect x={x - 3} y={y - 12 - barH} width={6} height={barH} rx={2}
                    className={`queue-bar ${q >= 15 ? "warn" : ""}`} />
            </g>
          );
        })}
        {placed.map((b) => {
          const load = b.occupancy / b.capacity;
          const cls = ["bus", b.stale ? "stale" : "", b.holding_s ? "holding" : "", load >= 0.9 ? "full" : ""].join(" ");
          return (
            <g key={b.bus_id} className={cls}
               style={{ transform: `translate(${b.x}px, ${b.y}px)` }}>
              <title>{`${b.bus_id} · ${b.occupancy}/${b.capacity} onboard · ${
                b.stale ? `STALE, last GPS ${b.freshness_s ?? "?"} s ago` : "live GPS"}${
                b.holding_s ? ` · holding ${b.holding_s}s` : ""}`}</title>
              {b.holding_s ? <circle r={17} className="hold-ring" /> : null}
              <circle r={12} className="bus-body" />
              <circle r={12} className="bus-load"
                      strokeDasharray={`${(load * 75.4).toFixed(1)} 75.4`} transform="rotate(-90)" />
              <text className="bus-label" dy="4" textAnchor="middle">
                {b.stale ? "?" : b.bus_id.slice(-2)}
              </text>
            </g>
          );
        })}
      </svg>
      <div className="legend">
        <span><i className="lg-control" /> control point (holds allowed)</span>
        <span><i className="lg-bus" /> bus · ring = occupancy</span>
        <span><i className="lg-hold" /> holding</span>
        <span><i className="lg-stale" /> stale GPS (frozen at last fix)</span>
        <span><i className="lg-queue" /> queue (amber ≥ 15)</span>
      </div>
    </div>
  );
}
