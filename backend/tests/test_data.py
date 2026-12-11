"""Step 1 tests: T01 data validation, T05/T06 event repeatability and matching."""
import copy
import csv
import json

import numpy as np
import pytest

from backend.config import (DATA_DIR, DataValidationError, load_config, load_route,
                            target_headway_s, validate_route)
from backend.events import MAX_TRIP_STOPS, generate_events


@pytest.fixture(scope="module")
def raw():
    stops = json.loads((DATA_DIR / "stops.json").read_text())
    segs = json.loads((DATA_DIR / "segments.json").read_text())
    with open(DATA_DIR / "demand_profiles.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    return stops, segs, rows


def test_real_data_loads():
    route = load_route()
    cfg = load_config()
    assert route.n_stops == 12
    assert route.stops[0].stop_id == "S01" and route.stops[0].control_point
    assert {s.stop_id for s in route.stops if s.control_point} == {"S01", "S04", "S08"}
    assert route.provenance == "synthetic"
    h = target_headway_s(route, cfg)
    assert h % cfg.step_s == 0 and 120 <= h <= 300


def test_T01_missing_stop_rejected(raw):
    stops, segs, rows = copy.deepcopy(raw)
    del stops["stops"][5]
    with pytest.raises(DataValidationError):
        validate_route(stops, segs, rows)


def test_T01_broken_loop_rejected(raw):
    stops, segs, rows = copy.deepcopy(raw)
    segs["segments"][-1]["to_stop"] = "S05"
    with pytest.raises(DataValidationError, match="broken loop"):
        validate_route(stops, segs, rows)


def test_T01_negative_demand_rejected(raw):
    stops, segs, rows = copy.deepcopy(raw)
    rows[0]["arrivals_per_minute"] = "-1"
    with pytest.raises(DataValidationError):
        validate_route(stops, segs, rows)


@pytest.mark.parametrize("bad", [{"capacity": 0}, {"step_s": 7}, {"mode": "magic"},
                                 {"scenario": "flood"}])
def test_T01_invalid_config_rejected(bad):
    with pytest.raises(DataValidationError):
        load_config(**bad)


@pytest.mark.parametrize("scenario", ["normal", "rush", "traffic", "surge", "gps"])
def test_T05_same_seed_same_events(scenario):
    route = load_route()
    a = generate_events(route, load_config(scenario=scenario, seed=7))
    b = generate_events(route, load_config(scenario=scenario, seed=7))
    assert a.event_hash == b.event_hash
    assert np.array_equal(a.arrival_s, b.arrival_s)
    c = generate_events(route, load_config(scenario=scenario, seed=8))
    assert c.event_hash != a.event_hash


def test_T06_events_independent_of_mode():
    route = load_route()
    hashes = {generate_events(route, load_config(mode=m, seed=3)).event_hash
              for m in ("fixed", "headway", "flowsync")}
    assert len(hashes) == 1


def test_event_contents_sane():
    route = load_route()
    cfg = load_config(scenario="surge", seed=1)
    ev = generate_events(route, cfg)
    assert np.all(np.diff(ev.arrival_s) >= 0)
    assert ev.arrival_s.min() >= 0 and ev.arrival_s.max() < cfg.measure_end_s
    hops = (ev.destination - ev.origin) % route.n_stops
    assert hops.min() >= 1 and hops.max() <= MAX_TRIP_STOPS
    # surge window really raises S07 demand
    s07 = route.index_of("S07")
    w = ev.windows
    in_w = ((ev.arrival_s >= w["start_s"]) & (ev.arrival_s < w["end_s"]) & (ev.origin == s07)).sum()
    expected_base = route.base_rate(s07, w["start_s"]) * (w["end_s"] - w["start_s"]) / 60
    assert in_w > 1.8 * expected_base


def test_gps_outage_and_traffic_override():
    route = load_route()
    cfg = load_config(scenario="gps")
    ev = generate_events(route, cfg)
    t = ev.windows["start_s"] + 5
    assert not ev.gps_available(2, "BUS003", 0, t)
    assert ev.gps_available(0, "BUS001", 0, t) in (True, False)  # random drops allowed
    cfg_t = load_config(scenario="traffic")
    ev_t = generate_events(route, cfg_t)
    seg = route.index_of("S05")
    t_in = ev_t.windows["start_s"] + 10
    base = ev_t.travel_mult[seg, int(t_in // 900)]
    assert ev_t.travel_multiplier(seg, t_in) == pytest.approx(base * 1.8)
