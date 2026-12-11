"""Telemetry adapter: the ONLY bridge from simulation truth to what the
controller is allowed to see (SRS 5, 8).

Each tick it samples truth the way field devices would:
- conductor smartphone: GPS position + phase + occupancy count, when the ping
  gets through (scheduled outages and random drops come from ExternalEvents)
- stop counters: aggregate cumulative arrival count and current queue size
- the published timetable (terminal slots) is known to the dispatcher

Missing pings keep the last known values and age; a bus is STALE when its
last update is older than STALE_AFTER_S. Nothing personally identifying is
observed: only counts.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from backend.config import Route, RunConfig, target_headway_s

STALE_AFTER_S = 30
COUNT_FRESH_S = 60


@dataclass
class ObservedBus:
    bus_id: str
    idx: int
    segment_index: int          # travel: segment being driven; at stop: stop index
    progress: float
    at_stop: bool
    visit_id: int
    occupancy: int
    observed_at_s: int
    stop_arrival_obs_s: int | None   # when this visit was first observed
    next_terminal_slot_s: float      # published timetable
    freshness_s: int = 0
    stale: bool = False


@dataclass
class ObservedStop:
    stop_id: str
    queue_count: int
    arrivals_cum: int
    observed_at_s: int


@dataclass
class ObservedState:
    """Everything a controller may use. Contains no reference to the
    simulation or to future events (test T10)."""
    t: int
    headway_target_s: int
    buses: list[ObservedBus]
    stops: list[ObservedStop]
    gps_coverage: float
    count_coverage: float
    # observed stop departures (AVL log): per stop, recent (t_dep_s, bus_id)
    stop_departures: list[list[tuple[float, str]]] = field(default_factory=list)

    @property
    def quality(self) -> float:
        return 0.7 * self.gps_coverage + 0.3 * self.count_coverage

    def bus(self, bus_id: str) -> ObservedBus | None:
        return next((b for b in self.buses if b.bus_id == bus_id), None)


@dataclass
class Telemetry:
    route: Route
    cfg: RunConfig
    _last: dict = field(default_factory=dict)       # bus_id -> ObservedBus
    _visit_seen: dict = field(default_factory=dict)  # (bus_id, visit) -> first obs time
    _dep_log: dict = field(default_factory=dict)     # stop index -> deque[(t, bus_id)]

    def publish(self, sim) -> ObservedState:
        t, ev = sim.t, sim.events
        buses = []
        for b in sim.buses:
            if ev.gps_available(b.idx, b.bus_id, sim.tick_idx, t):
                prev = self._last.get(b.bus_id)
                if prev is not None and prev.visit_id >= 0 and prev.at_stop and not b.at_stop:
                    # departure seen; if pings were missed, back-date by progress
                    t_dep = t - b.progress * self.route.segments[b.segment_index].travel_s
                    log = self._dep_log.setdefault(prev.segment_index, deque(maxlen=6))
                    log.append((max(float(prev.observed_at_s), t_dep), b.bus_id))
                key = (b.bus_id, b.visit_id)
                if b.at_stop and key not in self._visit_seen:
                    self._visit_seen[key] = t
                ob = ObservedBus(
                    bus_id=b.bus_id, idx=b.idx, segment_index=b.segment_index,
                    progress=b.progress, at_stop=b.at_stop, visit_id=b.visit_id,
                    occupancy=len(b.onboard_ids), observed_at_s=t,
                    stop_arrival_obs_s=self._visit_seen.get(key) if b.at_stop else None,
                    next_terminal_slot_s=b.next_terminal_slot_s)
                self._last[b.bus_id] = ob
            ob = self._last.get(b.bus_id)
            if ob is None:   # never seen yet: publish an explicitly stale placeholder
                ob = ObservedBus(b.bus_id, b.idx, 0, 0.0, False, -1, 0, -10**9, None,
                                 b.next_terminal_slot_s)
                self._last[b.bus_id] = ob
            age = t - ob.observed_at_s
            ob.freshness_s = age
            ob.stale = age > STALE_AFTER_S
            buses.append(ob)
        stops = [ObservedStop(s.stop_id, len(sim.queues[i]), sim.stop_arrivals_cum[i], t)
                 for i, s in enumerate(self.route.stops)]
        gps_cov = sum(1 for o in buses if o.freshness_s <= STALE_AFTER_S) / len(buses)
        count_cov = sum(1 for s in stops if t - s.observed_at_s <= COUNT_FRESH_S) / len(stops)
        # copies, so a controller can never mutate adapter state
        return ObservedState(t=t, headway_target_s=target_headway_s(self.route, self.cfg),
                             buses=[ObservedBus(**vars(o)) for o in buses], stops=stops,
                             gps_coverage=gps_cov, count_coverage=count_cov,
                             stop_departures=[list(self._dep_log.get(i, ()))
                                              for i in range(self.route.n_stops)])
