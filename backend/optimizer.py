"""FlowSync rollout model (Mode C).

A fast, deterministic, fluid approximation of the next `horizon_s` seconds,
built ONLY from ObservedState + forecasts:
- queues grow at the forecast rate (fractional passengers allowed)
- on arrival a bus drops 1/3 of its load (mean trip = 3 stops under the
  documented uniform 1-5 stop OD model), then boards up to capacity
- dwell = 10 + 2B + 1.5A (+ turnaround and timetable slot at the terminal)
- one candidate action (hold the candidate bus for h seconds) is applied

Cost J = 0.40 W + 0.25 Hvar + 0.25 C + 0.10 D, each term normalised by
expected passengers / headway. The same function scores "no action", so options compare on
the same horizon.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass

from backend.config import Route, RunConfig
from backend.forecasting import DemandForecaster, TravelTimeEstimator, nominal_dwell
from backend.telemetry import ObservedState

WEIGHTS = {"W": 0.40, "Hvar": 0.25, "C": 0.25, "D": 0.10}
ALIGHT_FRACTION = 1.0 / 3.0


@dataclass
class RolloutResult:
    J: float
    W: float
    Hvar: float
    C: float
    D: float
    raw: dict


def rollout_cost(obs: ObservedState, route: Route, cfg: RunConfig,
                 fc: DemandForecaster, tt: TravelTimeEstimator,
                 hold_bus: str | None = None, hold_s: int = 0) -> RolloutResult:
    n, now, H = route.n_stops, obs.t, obs.headway_target_s
    end = now + cfg.horizon_s
    cycle = H * cfg.fleet_size
    lam = [fc.rate(i, now) / 60.0 for i in range(n)]            # pax per second
    q = [float(s.queue_count) for s in obs.stops]
    q_t = [float(now)] * n
    W = 0.0

    def integrate(i: int, T: float) -> None:
        nonlocal W
        d = T - q_t[i]
        if d > 0:
            W += q[i] * d + 0.5 * lam[i] * d * d
            q[i] += lam[i] * d
            q_t[i] = T

    occ: dict[str, float] = {}
    slot: dict[str, float] = {}
    deps: list[list[float]] = [[] for _ in range(n)]
    heap: list[tuple[float, str, int]] = []      # (arrival time, bus_id, stop)

    def depart(bus_id: str, stop: int, ready: float) -> None:
        t_dep = ready
        if stop == 0:
            s = slot[bus_id]
            if t_dep < s:
                t_dep = s
            nxt = s + cycle
            while nxt <= t_dep:
                nxt += cycle
            slot[bus_id] = nxt
        if bus_id == hold_bus and stop == cand_stop and not held[0]:
            t_dep += hold_s
            held[0] = True
        if t_dep <= end:
            deps[stop].append(t_dep)
            heapq.heappush(heap, (t_dep + tt.travel_s(stop), bus_id, (stop + 1) % n))

    cand = obs.bus(hold_bus) if hold_bus else None
    cand_stop = cand.segment_index if cand else -1
    held = [False]
    for b in obs.buses:
        occ[b.bus_id] = float(b.occupancy)
        slot[b.bus_id] = b.next_terminal_slot_s
        lag = max(0, now - b.observed_at_s)
        if b.at_stop:
            seen = b.stop_arrival_obs_s if b.stop_arrival_obs_s is not None else b.observed_at_s
            ready = max(float(now), seen + nominal_dwell(route, cfg, b.segment_index))
            depart(b.bus_id, b.segment_index, ready)
        else:
            t_arr = now + max(0.0, (1 - b.progress) * tt.travel_s(b.segment_index) - lag)
            heapq.heappush(heap, (t_arr, b.bus_id, (b.segment_index + 1) % n))

    while heap:
        T, bid, stop = heapq.heappop(heap)
        if T > end:
            break
        integrate(stop, T)
        A = occ[bid] * ALIGHT_FRACTION
        load = occ[bid] - A
        B = min(q[stop], cfg.capacity - load)
        q[stop] -= B
        occ[bid] = load + B
        dwell = cfg.dwell_base_s + cfg.board_s * B + cfg.alight_s * A
        if stop == 0:
            dwell += cfg.terminal_turnaround_s
        depart(bid, stop, T + dwell)

    for i in range(n):
        integrate(i, end)

    errs = []
    for d in deps:
        d.sort()
        errs += [((b - a - H) / H) ** 2 for a, b in zip(d, d[1:])]
    Hvar = sum(errs) / len(errs) if errs else 0.0
    C = sum(q)
    D = (cand.occupancy * hold_s) if cand else 0.0

    expected = sum(s.queue_count for s in obs.stops) + sum(lam) * cfg.horizon_s
    onboard = sum(b.occupancy for b in obs.buses)
    Wn = W / (H * max(1.0, expected))
    Cn = C / max(1.0, expected)
    Dn = D / (H * max(1.0, onboard))
    J = WEIGHTS["W"] * Wn + WEIGHTS["Hvar"] * Hvar + WEIGHTS["C"] * Cn + WEIGHTS["D"] * Dn
    return RolloutResult(J=J, W=Wn, Hvar=Hvar, C=Cn, D=Dn,
                         raw={"W_pax_s": W, "C_pax": C, "D_pax_s": D, "n_gaps": len(errs)})
