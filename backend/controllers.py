"""Control strategies, confidence fallback and recommendation lifecycle (SRS 7, 8).

Pure policy functions (`headway_policy`, `flowsync_policy`) take only
ObservedState + estimators + static route/config. They never see the
Simulation or ExternalEvents (test T10). `ControlLoop` is the harness that
plugs telemetry -> policy -> approval -> Simulation.request_hold.

Decision timing (identical for headway and flowsync): each bus is evaluated
once per visit to an authorized control point (S01, S04, S08), on the first
tick its stop arrival is observed with fresh GPS. Approved holds start after
the natural dwell.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from backend.config import Route, RunConfig
from backend.forecasting import DemandForecaster, TravelTimeEstimator, gaps
from backend.optimizer import rollout_cost
from backend.telemetry import ObservedState, Telemetry

HOLD_OPTIONS = (30, 60, 90)
MIN_IMPROVEMENT = 0.001       # SRS initial 0.01; tuned on dev seeds 1-3 (cost scale is small)
FULL_CONFIDENCE = 0.80
MIN_CONFIDENCE = 0.50
REC_TTL_S = 60


@dataclass
class Decision:
    hold_s: int
    reason: str
    confidence: float
    level: str                     # "full" | "conservative" | "fallback"
    predicted: dict = field(default_factory=dict)


def _floor_step(x: float, step: int) -> int:
    return int(max(0.0, x) // step) * step


# ------------------------------------------------------------------ safety
def safety_check(obs: ObservedState, route: Route, cfg: RunConfig, bus_id: str,
                 hold_s: int, front: float | None, rear: float | None) -> tuple[bool, str]:
    """Controller-side gate on OBSERVED state (Simulation.request_hold
    re-checks truth at execution)."""
    H = obs.headway_target_s
    b = obs.bus(bus_id)
    if b is None:
        return False, "unknown bus"
    if b.stale:
        return False, "stale telemetry"
    if not b.at_stop:
        return False, "bus is moving"
    if not route.stops[b.segment_index].control_point:
        return False, "not an authorized control point"
    if hold_s < 0 or hold_s > cfg.max_hold_s or hold_s % cfg.step_s:
        return False, "hold outside 0-90 s"
    if hold_s == 0:
        return True, "no action"
    if rear is not None and rear - hold_s < 0.5 * H:
        return False, "follower would get too close (rear gap < 0.5H)"
    if front is not None and front + hold_s > 1.5 * H:
        return False, "would open a gap ahead > 1.5H"
    return True, "ok"


# ------------------------------------------------------------------ Mode B
def headway_policy(obs: ObservedState, route: Route, cfg: RunConfig, bus_id: str,
                   dead_reckon: bool = False) -> Decision:
    """Conventional headway control: no demand forecast."""
    H = obs.headway_target_s
    front, rear, _, _ = gaps(route, cfg, obs, bus_id, dead_reckon)
    conf = obs.quality
    if front is None:
        return Decision(0, "no observed departure ahead yet", conf, "conservative")
    pred = {"front_gap_s": round(front), "rear_gap_s": round(rear)}
    if front < 0.5 * H and rear > front:
        hold = min(cfg.max_hold_s, _floor_step((rear - front) / 2, cfg.step_s))
        ok, why = safety_check(obs, route, cfg, bus_id, hold, front, rear)
        if ok and hold > 0:
            return Decision(hold, f"too close to bus ahead ({front:.0f}s < {0.5 * H:.0f}s); "
                                  f"equalise gaps", conf, "conservative", pred)
        return Decision(0, f"headway hold blocked: {why}", conf, "conservative", pred)
    return Decision(0, "gaps acceptable", conf, "conservative", pred)


# ------------------------------------------------------------------ Mode C
def flowsync_policy(obs: ObservedState, route: Route, cfg: RunConfig, bus_id: str,
                    fc: DemandForecaster, tt: TravelTimeEstimator) -> Decision:
    conf = obs.quality
    if conf < MIN_CONFIDENCE:
        return Decision(0, f"scheduled fallback: data quality {conf:.2f} < {MIN_CONFIDENCE}",
                        conf, "fallback")
    front, rear, leader, follower = gaps(route, cfg, obs, bus_id, dead_reckon=True, tt=tt)
    stale = [b.bus_id for b in (obs.bus(bus_id), leader, follower) if b is not None and b.stale]
    if front is None:
        return Decision(0, "no observed departure ahead yet", conf, "full")
    if stale:
        return Decision(0, f"local fallback: stale GPS for {', '.join(stale)}", conf, "fallback",
                        {"front_gap_s": round(front), "rear_gap_s": round(rear)})
    if conf < FULL_CONFIDENCE:
        d = headway_policy(obs, route, cfg, bus_id, dead_reckon=True)
        d.reason = f"conservative mode (quality {conf:.2f}): " + d.reason
        return d

    base = rollout_cost(obs, route, cfg, fc, tt)
    options = []
    for h in HOLD_OPTIONS:
        ok, _ = safety_check(obs, route, cfg, bus_id, h, front, rear)
        if ok:
            options.append((rollout_cost(obs, route, cfg, fc, tt, bus_id, h), h))
    pred = {"front_gap_s": round(front), "rear_gap_s": round(rear),
            "J_no_action": round(base.J, 4),
            "J_options": {h: round(r.J, 4) for r, h in options}}
    if not options:
        return Decision(0, "no safe hold available", conf, "full", pred)
    best, h = min(options, key=lambda x: (round(x[0].J, 9), x[1]))
    if base.J - best.J >= MIN_IMPROVEMENT:
        pct = 100 * (base.W - best.W) / base.W if base.W else 0.0
        return Decision(h, f"hold {h}s: predicted cost {base.J:.3f} -> {best.J:.3f} "
                           f"(predicted waiting {-pct:+.1f}%, gap ahead {front:.0f}s, behind {rear:.0f}s)",
                        conf, "full", pred)
    return Decision(0, "no hold improves predicted cost enough", conf, "full", pred)


# ------------------------------------------------------------------ lifecycle
class StaleRecommendation(Exception):
    """Approval refused: recommendation no longer pending (HTTP 409)."""


@dataclass
class Recommendation:
    id: str
    bus_id: str
    visit_id: int
    stop_id: str
    action: str
    hold_s: int
    created_s: int
    expires_s: int
    confidence: float
    level: str
    predicted: dict
    reason: str
    status: str = "pending"     # pending | executed | rejected | expired | blocked
    decided_s: int | None = None
    block_reason: str = ""

    def to_dict(self) -> dict:
        return dict(vars(self))


class RecommendationBook:
    def __init__(self, run_id: str = "run"):
        self.run_id = run_id
        self._ids = itertools.count(1)
        self.items: dict[str, Recommendation] = {}

    def create(self, obs: ObservedState, route: Route, bus_id: str, d: Decision) -> Recommendation:
        b = obs.bus(bus_id)
        rid = f"{self.run_id}-rec{next(self._ids):04d}"
        rec = Recommendation(rid, bus_id, b.visit_id, route.stops[b.segment_index].stop_id,
                             "hold", d.hold_s, obs.t, obs.t + REC_TTL_S, round(d.confidence, 3),
                             d.level, d.predicted, d.reason)
        self.items[rid] = rec
        return rec

    def approve(self, rec_id: str, sim) -> Recommendation:
        rec = self.items[rec_id]                       # KeyError -> 404
        if rec.status == "executed":
            return rec                                 # idempotent
        if rec.status != "pending":
            raise StaleRecommendation(f"recommendation is {rec.status}")
        if sim.t >= rec.expires_s:
            rec.status, rec.decided_s = "expired", sim.t
            raise StaleRecommendation("recommendation expired")
        res = sim.request_hold(rec.bus_id, rec.visit_id, rec.hold_s)   # revalidate on truth
        rec.decided_s = sim.t
        if res.ok:
            rec.status = "executed"
        else:
            rec.status, rec.block_reason = "blocked", res.reason
            raise StaleRecommendation(f"blocked at approval: {res.reason}")
        return rec

    def reject(self, rec_id: str, t: int) -> Recommendation:
        rec = self.items[rec_id]
        if rec.status == "pending":
            rec.status, rec.decided_s = "rejected", t
        return rec

    def expire(self, obs: ObservedState) -> None:
        for rec in self.items.values():
            if rec.status != "pending":
                continue
            b = obs.bus(rec.bus_id)
            left = b is not None and not b.stale and (b.visit_id != rec.visit_id or not b.at_stop)
            if obs.t >= rec.expires_s or left:
                rec.status, rec.decided_s = "expired", obs.t

    def pending(self) -> list[Recommendation]:
        return [r for r in self.items.values() if r.status == "pending"]


# ------------------------------------------------------------------ harness
class ControlLoop:
    """Simulation hook: telemetry -> estimators -> policy -> approval."""

    def __init__(self, route: Route, cfg: RunConfig, mode: str | None = None,
                 approval_mode: str | None = None, run_id: str = "run"):
        self.route, self.cfg = route, cfg
        self.mode = mode or cfg.mode
        self.approval_mode = approval_mode or cfg.approval_mode
        self.telemetry = Telemetry(route, cfg)
        self.fc = DemandForecaster(route)
        self.tt = TravelTimeEstimator(route)
        self.book = RecommendationBook(run_id)
        self.obs: ObservedState | None = None
        self._evaluated: set[tuple[str, int]] = set()
        self.decisions: list[dict] = []

    def __call__(self, sim) -> None:
        obs = self.telemetry.publish(sim)
        self.obs = obs
        self.fc.update(obs)
        self.tt.update(obs)
        self.book.expire(obs)
        if self.mode == "fixed":
            return
        for b in obs.buses:
            if b.stale or not b.at_stop or b.observed_at_s != obs.t:
                continue
            if not self.route.stops[b.segment_index].control_point:
                continue
            key = (b.bus_id, b.visit_id)
            if key in self._evaluated:
                continue
            self._evaluated.add(key)
            if self.mode == "headway":
                d = headway_policy(obs, self.route, self.cfg, b.bus_id)
            else:
                d = flowsync_policy(obs, self.route, self.cfg, b.bus_id, self.fc, self.tt)
            self.decisions.append({"t": obs.t, "bus_id": b.bus_id, "stop": b.segment_index,
                                   "hold_s": d.hold_s, "level": d.level, "reason": d.reason})
            if d.hold_s <= 0:
                continue
            rec = self.book.create(obs, self.route, b.bus_id, d)
            if self.approval_mode == "auto":
                try:
                    self.book.approve(rec.id, sim)
                except StaleRecommendation:
                    pass
