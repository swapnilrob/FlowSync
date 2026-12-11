"""Pre-generated, immutable external events (SRS section 5).

Events are generated from (route, config.seed, config.scenario) BEFORE any
strategy runs, so fixed / headway / flowsync see exactly the same passengers,
traffic and telemetry outages. The controller must never read this object;
only the simulator (truth) and telemetry adapter do.

OD model (documented, also used by the FlowSync rollout): each passenger's
destination is uniformly 1..5 stops downstream, wrapping round the loop.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import numpy as np

from backend.config import Route, RunConfig

MIN_TRIP_STOPS = 1
MAX_TRIP_STOPS = 5
TRAFFIC_BUCKET_S = 900          # 15-minute buckets for travel-time variation
TRAFFIC_SIGMA = 0.08            # "small seeded variation" on nominal times
TELEMETRY_DROP_P = 0.02         # random missed GPS ping per bus per tick


@dataclass(frozen=True)
class Window:
    start_s: int
    end_s: int

    def contains(self, t: float) -> bool:
        return self.start_s <= t < self.end_s


@dataclass
class ExternalEvents:
    seed: int
    scenario: str
    # passengers, sorted by arrival time; index == passenger_id
    arrival_s: np.ndarray        # int64
    origin: np.ndarray           # stop index
    destination: np.ndarray      # stop index
    # traffic: base multiplier per (segment, 15-min bucket) + scenario override
    travel_mult: np.ndarray      # float, shape (n_segments, n_buckets)
    traffic_override: list[tuple[int, Window, float]] = field(default_factory=list)
    # telemetry: scheduled outages + random single-tick drops
    outages: list[tuple[str, Window]] = field(default_factory=list)
    ping_dropped: np.ndarray | None = None   # bool, shape (fleet, n_ticks)
    windows: dict = field(default_factory=dict)
    event_hash: str = ""

    @property
    def n_passengers(self) -> int:
        return int(self.arrival_s.size)

    def travel_multiplier(self, seg_idx: int, t_s: float) -> float:
        b = min(int(t_s // TRAFFIC_BUCKET_S), self.travel_mult.shape[1] - 1)
        m = float(self.travel_mult[seg_idx, b])
        for s, w, mult in self.traffic_override:
            if s == seg_idx and w.contains(t_s):
                m *= mult
        return m

    def gps_available(self, bus_idx: int, bus_id: str, tick_idx: int, t_s: float) -> bool:
        for bid, w in self.outages:
            if bid == bus_id and w.contains(t_s):
                return False
        if self.ping_dropped is not None and tick_idx < self.ping_dropped.shape[1]:
            return not bool(self.ping_dropped[bus_idx, tick_idx])
        return True

    def manifest(self) -> dict:
        return {
            "seed": self.seed,
            "scenario": self.scenario,
            "event_hash": self.event_hash,
            "n_passengers": self.n_passengers,
            "windows": self.windows,
            "od_model": f"uniform {MIN_TRIP_STOPS}-{MAX_TRIP_STOPS} stops downstream",
            "traffic_sigma": TRAFFIC_SIGMA,
            "telemetry_drop_p": TELEMETRY_DROP_P,
        }


def _scenario_windows(cfg: RunConfig, route: Route) -> dict:
    """Absolute-time windows for the active scenario (relative to measure start)."""
    sw = cfg.scenario_windows.get(cfg.scenario, {})
    if cfg.scenario == "normal" or not sw:
        return {}
    w = dict(sw)
    w["start_s"] = cfg.measure_start_s + int(sw["start_min"] * 60)
    w["end_s"] = cfg.measure_start_s + int(sw["end_min"] * 60)
    return w


def generate_events(route: Route, cfg: RunConfig) -> ExternalEvents:
    ss = np.random.SeedSequence([cfg.seed, 2027])
    rng_arr, rng_od, rng_traffic, rng_tel = (np.random.default_rng(s) for s in ss.spawn(4))
    n = route.n_stops
    win = _scenario_windows(cfg, route)
    window = Window(win["start_s"], win["end_s"]) if win else None

    # ---- passenger arrivals: Poisson per stop per minute, warm-up + measure only
    times, origins = [], []
    n_minutes = cfg.measure_end_s // 60
    for minute in range(n_minutes):
        t0 = minute * 60
        for i in range(n):
            rate = route.base_rate(i, t0)
            if window and window.contains(t0):
                if cfg.scenario == "rush":
                    rate *= win["demand_mult"]
                elif cfg.scenario == "surge" and route.stop_ids[i] == win["stop_id"]:
                    rate *= win["demand_mult"]
            k = rng_arr.poisson(rate)
            if k:
                times.extend(t0 + rng_arr.integers(0, 60, size=k))
                origins.extend([i] * k)
    arrival = np.asarray(times, dtype=np.int64)
    origin = np.asarray(origins, dtype=np.int64)
    order = np.lexsort((origin, arrival))          # stable: time, then stop
    arrival, origin = arrival[order], origin[order]
    hops = rng_od.integers(MIN_TRIP_STOPS, MAX_TRIP_STOPS + 1, size=arrival.size)
    destination = (origin + hops) % n

    # ---- traffic: per segment, per 15-min bucket, lognormal around 1.0
    n_buckets = cfg.end_s // TRAFFIC_BUCKET_S + 1
    travel_mult = np.exp(rng_traffic.normal(0.0, TRAFFIC_SIGMA, size=(n, n_buckets)))
    override = []
    if cfg.scenario == "traffic" and window:
        seg_idx = route.index_of(win["segment"][0])
        override.append((seg_idx, window, float(win["travel_mult"])))

    # ---- telemetry
    n_ticks = cfg.end_s // cfg.step_s + 1
    ping_dropped = rng_tel.random(size=(cfg.fleet_size, n_ticks)) < TELEMETRY_DROP_P
    outages = []
    if cfg.scenario == "gps" and window:
        outages = [(bid, window) for bid in win["bus_ids"]]

    ev = ExternalEvents(seed=cfg.seed, scenario=cfg.scenario, arrival_s=arrival,
                        origin=origin, destination=destination, travel_mult=travel_mult,
                        traffic_override=override, outages=outages,
                        ping_dropped=ping_dropped, windows=win)
    ev.event_hash = _hash(ev)
    return ev


def _hash(ev: ExternalEvents) -> str:
    h = hashlib.sha256()
    for arr in (ev.arrival_s, ev.origin, ev.destination, ev.ping_dropped):
        h.update(np.ascontiguousarray(arr).tobytes())
    h.update(np.round(ev.travel_mult, 9).tobytes())
    h.update(json.dumps([ev.scenario, ev.seed, ev.windows,
                         [(s, w.start_s, w.end_s, m) for s, w, m in ev.traffic_override],
                         [(b, w.start_s, w.end_s) for b, w in ev.outages]],
                        sort_keys=True, default=str).encode())
    return h.hexdigest()[:16]
