"""Step 2 tests: T02 conservation, T03 capacity/FIFO, T04 dwell/travel,
T05 repeatability, plus hold-request validation (part of T07)."""
import numpy as np
import pytest

from backend.config import load_config, load_route
from backend.events import generate_events
from backend.simulator import COMPLETED, ONBOARD, WAITING, Simulation


@pytest.fixture(scope="module")
def route():
    return load_route()


def make_sim(route, **over):
    over.setdefault("measure_s", 3600)
    over.setdefault("drain_s", 1800)
    cfg = load_config(**over)
    return Simulation(route, cfg, generate_events(route, cfg))


def check_conservation(sim):
    c = sim.counts()
    assert c["generated"] == c["waiting"] + c["onboard"] + c["completed"]
    queued = [pid for q in sim.queues for pid in q]
    onboard = [pid for b in sim.buses for pid in b.onboard_ids]
    everyone = queued + onboard
    assert len(everyone) == len(set(everyone)), "passenger in two places"
    assert len(queued) == c["waiting"] and len(onboard) == c["onboard"]
    assert all(sim.p_status[p] == WAITING for p in queued)
    assert all(sim.p_status[p] == ONBOARD for p in onboard)


def test_T02_conservation_throughout(route):
    sim = make_sim(route, scenario="rush", drain_s=3600)
    while not sim.done:
        sim.step()
        if sim.tick_idx % 97 == 0:
            check_conservation(sim)
    check_conservation(sim)
    # after the drain everyone generated has finished
    assert sim.counts()["completed"] == sim.events.n_passengers


def test_T03_capacity_and_fifo(route):
    sim = make_sim(route, scenario="surge", capacity=12)
    max_occ = 0
    while not sim.done:
        sim.step()
        max_occ = max(max_occ, max(len(b.onboard_ids) for b in sim.buses))
        for q in sim.queues:          # queues stay in arrival order (FIFO)
            arr = sim.events.arrival_s[list(q)]
            assert np.all(np.diff(arr) >= 0)
    assert max_occ <= 12
    assert sim.denial_events > 0, "small capacity should leave people behind"
    # FIFO: at each stop, boarding order follows arrival order
    ev = sim.events
    done = sim.p_status == COMPLETED
    for stop in range(route.n_stops):
        idx = np.where(done & (ev.origin == stop))[0]
        order = idx[np.lexsort((ev.arrival_s[idx], sim.p_boarded[idx]))]
        assert np.all(np.diff(ev.arrival_s[order]) >= 0)


def test_T04_no_skipped_stops_and_valid_durations(route):
    sim = make_sim(route, scenario="traffic")
    last_visit = {b.bus_id: (b.visit_id, b.last_stop) for b in sim.buses}
    while not sim.done:
        sim.step()
        for b in sim.buses:
            assert b.remaining_s > -sim.cfg.step_s
            assert 0.0 <= b.progress <= 1.0
            v, s = last_visit[b.bus_id]
            if b.visit_id != v:
                assert b.visit_id == v + 1, "two arrivals in one tick"
                if s >= 0 and v > 0:
                    assert b.last_stop == (s + 1) % route.n_stops, "skipped a stop"
                last_visit[b.bus_id] = (b.visit_id, b.last_stop)
    ev = sim.events
    done = sim.p_status == COMPLETED
    assert np.all(sim.p_boarded[done] >= ev.arrival_s[done])
    assert np.all(sim.p_alighted[done] > sim.p_boarded[done])
    assert sim.vehicle_km_measure > 0


@pytest.mark.parametrize("scenario", ["normal", "gps"])
def test_T05_repeatable(route, scenario):
    a = make_sim(route, scenario=scenario, seed=11).run()
    b = make_sim(route, scenario=scenario, seed=11).run()
    assert a.events.event_hash == b.events.event_hash
    assert np.array_equal(a.p_boarded, b.p_boarded, equal_nan=True)
    assert np.array_equal(a.p_alighted, b.p_alighted, equal_nan=True)
    assert a.denial_events == b.denial_events
    assert a.vehicle_km_measure == b.vehicle_km_measure


def test_initial_fleet_evenly_spaced(route):
    sim = make_sim(route)
    assert len(sim.buses) == sim.cfg.fleet_size
    assert len({b.bus_id for b in sim.buses}) == sim.cfg.fleet_size
    slots = [b.next_terminal_slot_s for b in sim.buses]
    assert np.allclose(np.diff(slots), sim.H)


def _run_until_bus_at(sim, stop_idx):
    while not sim.done:
        sim.step()
        for b in sim.buses:
            if b.phase == "dwell" and b.segment_index == stop_idx and b.remaining_s > 0:
                return b
    raise AssertionError("no bus reached stop")


def test_hold_request_validation(route):
    sim = make_sim(route)
    s04 = route.index_of("S04")
    bus = _run_until_bus_at(sim, s04)
    assert not sim.request_hold(bus.bus_id, bus.visit_id - 1, 30).ok          # stale visit
    assert not sim.request_hold(bus.bus_id, bus.visit_id, 120).ok             # > 90 s
    assert not sim.request_hold("BUS999", bus.visit_id, 30).ok                # unknown
    moving = next(b for b in sim.buses if b.phase == "travel")
    assert not sim.request_hold(moving.bus_id, moving.visit_id, 30).ok        # moving
    assert sim.request_hold(bus.bus_id, bus.visit_id, 60).ok
    assert not sim.request_hold(bus.bus_id, bus.visit_id, 30).ok              # duplicate
    # unauthorized stop
    s03 = route.index_of("S03")
    other = _run_until_bus_at(sim, s03)
    assert not sim.request_hold(other.bus_id, other.visit_id, 30).ok


def test_approved_hold_delays_departure(route):
    def run(hold):
        sim = make_sim(route)
        bus = _run_until_bus_at(sim, route.index_of("S04"))
        bid, visit = bus.bus_id, bus.visit_id
        if hold:
            assert sim.request_hold(bid, visit, hold).ok
        while not sim.done:
            sim.step()
            b = next(x for x in sim.buses if x.bus_id == bid)
            if b.phase == "travel" and b.segment_index == route.index_of("S04"):
                return sim.t, sim
    t0, _ = run(0)
    t1, sim = run(60)
    assert t1 - t0 == 60
    assert sim.hold_log and sim.hold_log[0]["hold_s"] == 60
