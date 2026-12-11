"""Step 3 tests: T07 hold constraints, T08 approval lifecycle, T09 GPS outage,
T10 no truth / future leakage into the controller."""
import ast
import dataclasses
from pathlib import Path

import numpy as np
import pytest

from backend.config import load_config, load_route
from backend.controllers import (ControlLoop, Decision, StaleRecommendation,
                                 flowsync_policy, headway_policy, safety_check)
from backend.events import ExternalEvents, generate_events
from backend.simulator import Simulation
from backend.telemetry import ObservedBus, ObservedState, ObservedStop

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def route():
    return load_route()


def run(route, mode, scenario="rush", seed=1, approval="auto", **over):
    over.setdefault("measure_s", 5400)
    over.setdefault("drain_s", 1800)
    cfg = load_config(scenario=scenario, mode=mode, seed=seed, approval_mode=approval, **over)
    loop = ControlLoop(route, cfg)
    sim = Simulation(route, cfg, generate_events(route, cfg), controller=loop)
    return sim, loop


# ------------------------------------------------------------------ T07
def test_T07_controller_holds_respect_limits(route):
    for mode in ("headway", "flowsync"):
        sim, loop = run(route, mode)
        sim.run()
        assert sim.hold_log, f"{mode} never held a bus"
        for h in sim.hold_log:
            assert 0 < h["hold_s"] <= sim.cfg.max_hold_s
            assert route.stops[h["stop"]].control_point
        per_visit = {}
        for h in sim.hold_log:
            k = (h["bus_id"], h["visit_id"])
            per_visit[k] = per_visit.get(k, 0) + h["hold_s"]
        assert max(per_visit.values()) <= sim.cfg.max_hold_s


def test_T07_fixed_mode_never_holds(route):
    sim, loop = run(route, "fixed")
    sim.run()
    assert sim.hold_log == [] and loop.book.items == {}


def test_T07_safety_check_rules(route):
    cfg = load_config()
    sim, loop = run(route, "fixed")
    while not any(b.at_stop and b.segment_index == 3 and loop.obs and not loop.obs.bus(b.bus_id).stale
                  for b in sim.buses):
        sim.step()
    obs = loop.obs
    bus = next(b for b in obs.buses if b.at_stop and b.segment_index == 3 and not b.stale)
    H = obs.headway_target_s
    assert safety_check(obs, route, cfg, bus.bus_id, 30, front=50, rear=3 * H)[0]
    assert not safety_check(obs, route, cfg, bus.bus_id, 120, 50, 3 * H)[0]          # > 90
    assert not safety_check(obs, route, cfg, bus.bus_id, 60, 50, 0.5 * H + 30)[0]    # rear too small
    assert not safety_check(obs, route, cfg, bus.bus_id, 60, 1.5 * H - 30, 3 * H)[0]  # front too big
    moving = next(b for b in obs.buses if not b.at_stop and not b.stale)
    assert not safety_check(obs, route, cfg, moving.bus_id, 30, 50, 3 * H)[0]


# ------------------------------------------------------------------ T08
def _first_pending(sim, loop):
    while not sim.done:
        sim.step()
        if loop.book.pending():
            return loop.book.pending()[0]
    raise AssertionError("no recommendation produced")


def test_T08_approve_once(route):
    sim, loop = run(route, "flowsync", approval="manual")
    rec = _first_pending(sim, loop)
    out = loop.book.approve(rec.id, sim)
    assert out.status == "executed"
    n_holds_before = len([b for b in sim.buses if b.pending_hold_s])
    again = loop.book.approve(rec.id, sim)          # idempotent, no second hold
    assert again.status == "executed"
    assert len([b for b in sim.buses if b.pending_hold_s]) == n_holds_before
    bus = next(b for b in sim.buses if b.bus_id == rec.bus_id)
    assert bus.pending_hold_s == rec.hold_s


def test_T08_reject_and_expire_never_apply(route):
    sim, loop = run(route, "flowsync", approval="manual")
    rec = _first_pending(sim, loop)
    loop.book.reject(rec.id, sim.t)
    assert rec.status == "rejected"
    with pytest.raises(StaleRecommendation):
        loop.book.approve(rec.id, sim)
    rec2 = _first_pending(sim, loop)
    bus_id = rec2.bus_id
    for _ in range(30):                              # let it expire (bus leaves / 60 s)
        sim.step()
    assert rec2.status == "expired"
    with pytest.raises(StaleRecommendation):
        loop.book.approve(rec2.id, sim)
    assert all(h["bus_id"] != bus_id or h["visit_id"] != rec2.visit_id for h in sim.hold_log)
    with pytest.raises(KeyError):
        loop.book.approve("nope", sim)


# ------------------------------------------------------------------ T09
def test_T09_gps_outage_goes_stale_and_blocks_holds(route):
    sim, loop = run(route, "flowsync", scenario="gps", measure_s=14400)
    w = sim.events.windows
    stale_seen = False
    while not sim.done:
        sim.step()
        if w["start_s"] + 40 <= sim.t < w["end_s"]:
            for bid in ("BUS003", "BUS007"):
                ob = loop.obs.bus(bid)
                assert ob.stale and ob.freshness_s > 30
                stale_seen = True
    assert stale_seen
    for h in sim.hold_log:
        if h["bus_id"] in ("BUS003", "BUS007"):
            assert not (w["start_s"] + 30 < h["t"] < w["end_s"]), "held a bus with stale GPS"
    reasons = " ".join(d["reason"] for d in loop.decisions
                       if w["start_s"] <= d["t"] < w["end_s"] + 300)
    assert "fallback" in reasons or not reasons


def test_T09_low_quality_falls_back(route):
    sim, loop = run(route, "fixed")
    for _ in range(200):
        sim.step()
    obs = loop.obs
    bad = dataclasses.replace(obs, gps_coverage=0.2)
    bus = next(b for b in obs.buses if not b.stale)
    d = flowsync_policy(bad, route, sim.cfg, bus.bus_id, loop.fc, loop.tt)
    assert d.hold_s == 0 and d.level == "fallback"


# ------------------------------------------------------------------ T10
def test_T10_observed_state_holds_no_truth():
    forbidden = (Simulation, ExternalEvents, np.ndarray)

    def walk(x, depth=0):
        assert not isinstance(x, forbidden), f"leak: {type(x)}"
        if depth > 4:
            return
        if dataclasses.is_dataclass(x):
            for f in dataclasses.fields(x):
                walk(getattr(x, f.name), depth + 1)
        elif isinstance(x, (list, tuple)):
            for y in x:
                walk(y, depth + 1)

    route = load_route()
    sim, loop = run(route, "flowsync", measure_s=3600)
    for _ in range(400):
        sim.step()
    walk(loop.obs)
    assert {f.name for f in dataclasses.fields(ObservedBus)}.isdisjoint(
        {"onboard_ids", "remaining_s", "destination"})


def test_T10_policy_modules_do_not_import_truth():
    for name in ("controllers.py", "forecasting.py", "optimizer.py"):
        tree = ast.parse((BACKEND / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mod = getattr(node, "module", "") or ""
                names = [a.name for a in node.names]
                assert "simulator" not in mod and "events" not in mod, f"{name} imports {mod}"
                assert not any("simulator" in n or "events" in n for n in names)


def test_T10_policy_runs_on_handmade_state(route):
    """Policies work from a hand-built ObservedState: they need nothing else."""
    cfg = load_config()
    H = 210
    buses = [ObservedBus(f"BUS{i + 1:03d}", i, (i * 12) // 20, 0.5, False, 1, 20, 1000, None,
                         5000.0) for i in range(20)]
    buses[0] = ObservedBus("BUS001", 0, 3, 0.0, True, 5, 30, 1000, 990, 5000.0)
    stops = [ObservedStop(s.stop_id, 4, 100, 1000) for s in route.stops]
    deps = [[] for _ in route.stops]
    deps[3] = [(980.0, "BUS020")]                     # bus ahead left 20 s ago: bunched
    obs = ObservedState(1000, H, buses, stops, 1.0, 1.0, deps)
    from backend.forecasting import DemandForecaster, TravelTimeEstimator
    d_b = headway_policy(obs, route, cfg, "BUS001")
    d_c = flowsync_policy(obs, route, cfg, "BUS001", DemandForecaster(route), TravelTimeEstimator(route))
    assert isinstance(d_b, Decision) and isinstance(d_c, Decision)
    assert d_b.hold_s > 0, d_b.reason
