"""Demand forecast, travel-time estimate, bus time-positions, headways and
ETAs. Inputs: ObservedState + static route/config only (SRS 7).

Headway definition used everywhere: each bus gets a "time position" tau =
nominal seconds from a terminal departure to where it is now (travel at
estimated speed + nominal dwell). The gap between two consecutive buses is
the difference in tau around the loop, i.e. the predicted separation of
their arrival times at a common downstream stop, not geographic distance.
"""
from __future__ import annotations

from backend.config import Route, RunConfig
from backend.telemetry import ObservedBus, ObservedState

EWMA_ALPHA = 0.4          # rate_hat = 0.4 latest + 0.6 previous
BLEND_EWMA = 0.7          # forecast = 0.7 EWMA + 0.3 historical profile
TT_ALPHA = 0.3            # travel-time factor smoothing


class DemandForecaster:
    """Per-stop arrivals/minute from aggregate stop counters."""

    def __init__(self, route: Route):
        self.route = route
        self.rate_hat = [route.base_rate(i, 0) for i in range(route.n_stops)]
        self._last_cum: list[int | None] = [None] * route.n_stops
        self._last_minute = -1
        self.history: list[tuple[int, list[float], list[float]]] = []  # (minute, forecast, observed)

    def update(self, obs: ObservedState) -> None:
        minute = obs.t // 60
        if minute == self._last_minute or obs.t % 60:
            return
        forecast_before = [self.rate(i, obs.t) for i in range(self.route.n_stops)]
        observed = []
        for i, s in enumerate(obs.stops):
            prev = self._last_cum[i]
            latest = float(s.arrivals_cum - prev) if prev is not None else self.rate_hat[i]
            self._last_cum[i] = s.arrivals_cum
            observed.append(latest)
            if prev is not None:
                self.rate_hat[i] = EWMA_ALPHA * latest + (1 - EWMA_ALPHA) * self.rate_hat[i]
        if self._last_minute >= 0:
            self.history.append((minute, forecast_before, observed))
        self._last_minute = minute

    def rate(self, stop_idx: int, t_s: float) -> float:
        """Forecast arrivals per minute at a stop for the next horizon."""
        return BLEND_EWMA * self.rate_hat[stop_idx] + (1 - BLEND_EWMA) * self.route.base_rate(stop_idx, t_s)

    def mae(self) -> float | None:
        errs = [abs(f - o) for _, fs, os_ in self.history for f, o in zip(fs, os_)]
        return sum(errs) / len(errs) if errs else None


class TravelTimeEstimator:
    """Learns a per-segment speed factor from observed traversals
    (fresh departure observation -> fresh arrival observation)."""

    def __init__(self, route: Route):
        self.route = route
        self.factor = [1.0] * route.n_stops
        self._dep: dict[str, tuple[int, int]] = {}    # bus -> (segment, observed departure t)
        self._prev: dict[str, ObservedBus] = {}

    def update(self, obs: ObservedState) -> None:
        for b in obs.buses:
            p = self._prev.get(b.bus_id)
            if b.stale or p is None or p.stale or b.observed_at_s != obs.t:
                self._prev[b.bus_id] = b
                continue
            if p.at_stop and not b.at_stop:                       # departed
                self._dep[b.bus_id] = (b.segment_index, obs.t)
            elif not p.at_stop and b.at_stop:                     # arrived
                dep = self._dep.pop(b.bus_id, None)
                seg = (b.segment_index - 1) % self.route.n_stops
                if dep and dep[0] == seg:
                    sample = (obs.t - dep[1]) / self.route.segments[seg].travel_s
                    self.factor[seg] = TT_ALPHA * sample + (1 - TT_ALPHA) * self.factor[seg]
            self._prev[b.bus_id] = b

    def travel_s(self, seg: int) -> float:
        return self.route.segments[seg].travel_s * self.factor[seg]


# ------------------------------------------------------------------ geometry
def nominal_dwell(route: Route, cfg: RunConfig, stop: int) -> float:
    return cfg.nominal_dwell_s + (cfg.terminal_turnaround_s if stop == 0 else 0)


def _tt(route: Route, tt: "TravelTimeEstimator | None", seg: int) -> float:
    return tt.travel_s(seg) if tt else route.segments[seg].travel_s


def predicted_departure(route: Route, cfg: RunConfig, b: ObservedBus, now: int) -> float:
    """When a bus that is AT a stop will leave it (nominal dwell, terminal slot)."""
    seen = b.stop_arrival_obs_s if b.stop_arrival_obs_s is not None else b.observed_at_s
    dep = max(float(now), seen + nominal_dwell(route, cfg, b.segment_index))
    if b.segment_index == 0:
        dep = max(dep, b.next_terminal_slot_s)
    return dep


def eta_to_stop(route: Route, cfg: RunConfig, b: ObservedBus, stop: int, now: int,
                tt: "TravelTimeEstimator | None" = None, dead_reckon: bool = True) -> float:
    """Seconds until bus b ARRIVES at `stop` (0 if it is there now). Includes
    nominal dwell at intermediate stops and the published terminal slot."""
    n = route.n_stops
    if b.at_stop:
        if b.segment_index == stop:
            return 0.0
        t = predicted_departure(route, cfg, b, now) + _tt(route, tt, b.segment_index)
    else:
        lag = max(0, now - b.observed_at_s) if dead_reckon else 0
        t = now + max(0.0, (1 - b.progress) * _tt(route, tt, b.segment_index) - lag)
    cur = (b.segment_index + 1) % n
    while cur != stop:
        dep = t + nominal_dwell(route, cfg, cur)
        if cur == 0:
            dep = max(dep, b.next_terminal_slot_s)
        t = dep + _tt(route, tt, cur)
        cur = (cur + 1) % n
    return t - now


def gaps(route: Route, cfg: RunConfig, obs: ObservedState, bus_id: str,
         dead_reckon: bool, tt: "TravelTimeEstimator | None" = None):
    """Headways around a bus that is at a stop k, in seconds:
    front = its predicted departure - the last observed departure from k
    rear  = follower's predicted departure from k - its predicted departure.
    Returns (front, rear, leader, follower); front/leader None if no
    departure from k has been observed yet."""
    c = obs.bus(bus_id)
    k = c.segment_index
    dep_c = predicted_departure(route, cfg, c, obs.t)
    deps = [(t, b) for t, b in obs.stop_departures[k] if b != bus_id] if obs.stop_departures else []
    front = leader = None
    if deps:
        t_last, lid = max(deps)
        front, leader = dep_c - t_last, obs.bus(lid)
    best = None
    for b in obs.buses:
        if b.bus_id == bus_id or (b.at_stop and b.segment_index == k):
            continue
        eta = eta_to_stop(route, cfg, b, k, obs.t, tt, dead_reckon)
        if best is None or (eta, b.bus_id) < best[:2]:
            best = (eta, b.bus_id, b)
    eta, _, follower = best
    dep_f = obs.t + eta + nominal_dwell(route, cfg, k)
    if k == 0:
        dep_f = max(dep_f, follower.next_terminal_slot_s)
    rear = dep_f - dep_c
    return front, rear, leader, follower
