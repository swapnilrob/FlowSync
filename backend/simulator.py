"""Ground-truth bus corridor simulation (SRS section 6).

One Simulation instance = one run of one strategy on one pre-generated world.
- step() advances exactly one tick (step_s seconds).
- snapshot() returns a read-only dict of TRUTH (for metrics / debugging only;
  the controller must use telemetry, never this).
- request_hold() is the only way a controller can change the simulation; it
  revalidates the hold against current truth (safety gate, SRS 7).

Tick order (fixed, documented):
  1. inject passengers whose arrival_s <= t into stop FIFO queues
  2. for each bus (stable id order): advance travel / dwell / hold by one tick;
     a bus that reaches a stop this tick alights, then boards once (FIFO,
     capacity-limited), then starts dwell = 10 + 2B + 1.5A (+20 s at terminal)
  3. controller hook (telemetry + recommendations), if attached
  4. for each bus that is ready to depart: terminal slot, then approved
     discretionary hold, then depart
Simplifications (documented limitations): passengers arriving during dwell
wait for the next bus; no boarding while holding; overtaking is allowed.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from backend.config import Route, RunConfig, target_headway_s
from backend.events import ExternalEvents

# passenger status codes
NOT_ARRIVED, WAITING, ONBOARD, COMPLETED = 0, 1, 2, 3
STATUS_NAMES = {NOT_ARRIVED: "not_arrived", WAITING: "waiting",
                ONBOARD: "onboard", COMPLETED: "completed"}


@dataclass
class Bus:
    bus_id: str
    idx: int
    phase: str                    # "travel" | "dwell" | "hold"
    segment_index: int            # travel: segment being driven; at stop: stop index
    remaining_s: float
    seg_total_s: float = 1.0
    onboard_ids: list = field(default_factory=list)
    last_stop: int = -1
    next_stop: int = 0
    visit_id: int = 0             # increments on every stop arrival
    hold_used_s: int = 0          # discretionary hold used this visit
    pending_hold_s: int = 0       # approved, not yet started
    hold_kind: str = ""           # "schedule" | "control"
    distance_km: float = 0.0
    next_terminal_slot_s: float = 0.0

    @property
    def at_stop(self) -> bool:
        return self.phase in ("dwell", "hold")

    @property
    def progress(self) -> float:
        if self.at_stop:
            return 0.0
        return float(min(1.0, max(0.0, 1.0 - self.remaining_s / self.seg_total_s)))


@dataclass
class HoldResult:
    ok: bool
    reason: str


class Simulation:
    def __init__(self, route: Route, cfg: RunConfig, events: ExternalEvents,
                 controller: Callable[["Simulation"], None] | None = None):
        self.route, self.cfg, self.events = route, cfg, events
        self.controller = controller
        self.n = route.n_stops
        self.H = target_headway_s(route, cfg)
        self.cycle_s = self.H * cfg.fleet_size          # terminal slot period
        self.control_stops = {i for i, s in enumerate(route.stops) if s.control_point}
        self.t = 0
        self.tick_idx = 0
        self._next_pax = 0

        P = events.n_passengers
        self.p_status = np.zeros(P, dtype=np.int8)
        self.p_boarded = np.full(P, np.nan)
        self.p_alighted = np.full(P, np.nan)
        self.p_denied = np.zeros(P, dtype=np.int32)
        self.p_bus = np.full(P, -1, dtype=np.int32)
        self.queues: list[deque] = [deque() for _ in range(self.n)]
        self.stop_last_arrival_s = [None] * self.n
        self.stop_arrivals_cum = [0] * self.n   # aggregate counter, read by telemetry

        # records consumed by metrics.py
        self.departures: list[list[float]] = [[] for _ in range(self.n)]
        self.denial_events = 0
        self.vehicle_km_measure = 0.0
        self.hold_delay_pax_s = 0.0     # onboard x discretionary hold seconds
        self.hold_log: list[dict] = []

        self.buses = self._init_buses()

    # ------------------------------------------------------------ setup
    def _init_buses(self) -> list[Bus]:
        """Evenly space the fleet: bus i is i*H of nominal time from its first
        terminal departure (slot i*H). Onboard lists start empty (warm-up)."""
        cfg, segs = self.cfg, self.route.segments
        # nominal phases walking BACKWARD from a terminal departure
        back: list[tuple[str, int, float]] = [
            ("dwell", 0, cfg.nominal_dwell_s + cfg.terminal_turnaround_s + cfg.schedule_recovery_s)]
        for j in range(self.n - 1, -1, -1):
            back.append(("travel", j, segs[j].travel_s))
            if j > 0:
                back.append(("dwell", j, cfg.nominal_dwell_s))
        buses = []
        for i in range(cfg.fleet_size):
            bus_id = f"BUS{i + 1:03d}"
            slot = i * self.H
            if i == 0:
                b = Bus(bus_id, i, "hold", 0, 0.0, hold_kind="schedule",
                        next_stop=1 % self.n, last_stop=0)
            else:
                d = float(slot) % self.cycle_s
                b = None
                for kind, j, dur in back:
                    if d < dur:
                        if kind == "travel":
                            b = Bus(bus_id, i, "travel", j, remaining_s=d, seg_total_s=segs[j].travel_s,
                                    last_stop=j, next_stop=(j + 1) % self.n)
                        else:
                            b = Bus(bus_id, i, "dwell", j, remaining_s=d, last_stop=j,
                                    next_stop=(j + 1) % self.n)
                        break
                    d -= dur
                if b is None:   # numerical edge: put it at the terminal
                    b = Bus(bus_id, i, "dwell", 0, 0.0, last_stop=0, next_stop=1)
            b.next_terminal_slot_s = float(slot)
            buses.append(b)
        return buses

    # ------------------------------------------------------------ main loop
    @property
    def done(self) -> bool:
        return self.t > self.cfg.end_s

    def run(self) -> "Simulation":
        while not self.done:
            self.step()
        return self

    def step(self) -> None:
        if self.done:
            return
        t, dt = self.t, self.cfg.step_s
        self._inject_arrivals(t)
        for bus in self.buses:
            self._advance(bus, dt)
        if self.controller is not None:
            self.controller(self)
        for bus in self.buses:
            if bus.at_stop and bus.remaining_s <= 0:
                self._try_depart(bus)
        self.t += dt
        self.tick_idx += 1

    # ------------------------------------------------------------ passengers
    def _inject_arrivals(self, t: int) -> None:
        ev = self.events
        while self._next_pax < ev.n_passengers and ev.arrival_s[self._next_pax] <= t:
            pid = self._next_pax
            o = int(ev.origin[pid])
            self.queues[o].append(pid)
            self.p_status[pid] = WAITING
            self.stop_last_arrival_s[o] = int(ev.arrival_s[pid])
            self.stop_arrivals_cum[o] += 1
            self._next_pax += 1

    def _arrive_at_stop(self, bus: Bus, stop: int) -> None:
        t = self.t
        bus.phase, bus.segment_index = "dwell", stop
        bus.last_stop, bus.next_stop = stop, (stop + 1) % self.n
        bus.visit_id += 1
        bus.hold_used_s = 0
        bus.pending_hold_s = 0
        bus.hold_kind = ""
        # alight first
        dest = self.events.destination
        staying = []
        A = 0
        for pid in bus.onboard_ids:
            if dest[pid] == stop:
                self.p_status[pid] = COMPLETED
                self.p_alighted[pid] = t
                A += 1
            else:
                staying.append(pid)
        bus.onboard_ids = staying
        # board once, FIFO, capacity-limited
        q = self.queues[stop]
        B = 0
        while q and len(bus.onboard_ids) < self.cfg.capacity:
            pid = q.popleft()
            bus.onboard_ids.append(pid)
            self.p_status[pid] = ONBOARD
            self.p_boarded[pid] = t
            self.p_bus[pid] = bus.idx
            B += 1
        if q:   # left behind: count once per passenger per bus visit
            for pid in q:
                self.p_denied[pid] += 1
            self.denial_events += len(q)
        cfg = self.cfg
        dwell = cfg.dwell_base_s + cfg.board_s * B + cfg.alight_s * A
        if stop == 0:
            dwell += cfg.terminal_turnaround_s
        bus.remaining_s = math.ceil(dwell / cfg.step_s) * cfg.step_s

    # ------------------------------------------------------------ buses
    def _advance(self, bus: Bus, dt: int) -> None:
        if bus.phase == "travel":
            move = min(dt, max(bus.remaining_s, 0.0))
            km = self.route.segments[bus.segment_index].distance_km * move / bus.seg_total_s
            bus.distance_km += km
            if self.cfg.measure_start_s <= self.t < self.cfg.measure_end_s:
                self.vehicle_km_measure += km
            bus.remaining_s -= dt
            if bus.remaining_s <= 0:
                self._arrive_at_stop(bus, (bus.segment_index + 1) % self.n)
        else:   # dwell or hold: one phase decrement per tick
            if bus.remaining_s > 0:
                if (bus.phase == "hold" and bus.hold_kind == "control"
                        and self.cfg.measure_start_s <= self.t < self.cfg.measure_end_s):
                    self.hold_delay_pax_s += len(bus.onboard_ids) * min(dt, bus.remaining_s)
                bus.remaining_s -= dt

    def _try_depart(self, bus: Bus) -> None:
        t = self.t
        stop = bus.segment_index
        # 1. terminal schedule (all modes)
        if stop == 0 and bus.hold_kind != "control" and t < bus.next_terminal_slot_s:
            bus.phase, bus.hold_kind = "hold", "schedule"
            bus.remaining_s = bus.next_terminal_slot_s - t
            return
        # 2. approved discretionary hold
        if bus.pending_hold_s > 0:
            bus.phase, bus.hold_kind = "hold", "control"
            bus.remaining_s = bus.pending_hold_s
            bus.hold_used_s += bus.pending_hold_s
            self.hold_log.append({"t": t, "bus_id": bus.bus_id, "stop": stop,
                                  "visit_id": bus.visit_id, "hold_s": bus.pending_hold_s,
                                  "onboard": len(bus.onboard_ids)})
            bus.pending_hold_s = 0
            return
        # 3. depart
        if stop == 0:
            slot = bus.next_terminal_slot_s
            nxt = slot + self.cycle_s
            while nxt <= t:
                nxt += self.cycle_s
            bus.next_terminal_slot_s = nxt
        self.departures[stop].append(float(t))
        seg = self.route.segments[stop]
        bus.phase, bus.hold_kind = "travel", ""
        bus.segment_index = stop
        bus.seg_total_s = seg.travel_s * self.events.travel_multiplier(stop, t)
        bus.remaining_s = bus.seg_total_s

    # ------------------------------------------------------------ control API
    def request_hold(self, bus_id: str, visit_id: int, hold_s: int) -> HoldResult:
        """Validate and queue a discretionary hold against CURRENT truth."""
        bus = next((b for b in self.buses if b.bus_id == bus_id), None)
        if bus is None:
            return HoldResult(False, "unknown bus")
        if not bus.at_stop:
            return HoldResult(False, "bus is moving")
        if bus.segment_index not in self.control_stops:
            return HoldResult(False, "not an authorized control point")
        if visit_id != bus.visit_id:
            return HoldResult(False, "stale visit")
        if hold_s <= 0 or hold_s % self.cfg.step_s:
            return HoldResult(False, "hold must be a positive multiple of step")
        if bus.pending_hold_s > 0 or (bus.phase == "hold" and bus.hold_kind == "control"):
            return HoldResult(False, "duplicate action for this visit")
        if bus.hold_used_s + hold_s > self.cfg.max_hold_s:
            return HoldResult(False, "exceeds max hold per visit")
        bus.pending_hold_s = hold_s
        return HoldResult(True, "queued")

    # ------------------------------------------------------------ views
    def snapshot(self) -> dict:
        """TRUTH snapshot (copies). Not for controller use."""
        return {
            "sim_time_s": self.t,
            "headway_target_s": self.H,
            "buses": [{
                "bus_id": b.bus_id, "phase": b.phase, "hold_kind": b.hold_kind,
                "segment_index": b.segment_index, "progress": round(b.progress, 4),
                "remaining_s": b.remaining_s, "occupancy": len(b.onboard_ids),
                "capacity": self.cfg.capacity, "last_stop": b.last_stop,
                "next_stop": b.next_stop, "visit_id": b.visit_id,
                "hold_used_s": b.hold_used_s, "distance_km": round(b.distance_km, 4),
                "next_terminal_slot_s": b.next_terminal_slot_s,
            } for b in self.buses],
            "stops": [{"stop_id": s.stop_id, "queue_count": len(self.queues[i]),
                       "last_arrival_s": self.stop_last_arrival_s[i]}
                      for i, s in enumerate(self.route.stops)],
            "counts": self.counts(),
        }

    def counts(self) -> dict:
        arrived = self._next_pax
        st = self.p_status[:arrived]
        return {"generated": int(arrived),
                "waiting": int((st == WAITING).sum()),
                "onboard": int((st == ONBOARD).sum()),
                "completed": int((st == COMPLETED).sum())}
