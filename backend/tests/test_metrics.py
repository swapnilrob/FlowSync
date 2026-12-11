"""Step 4 tests: T13 hand-calculated metrics, T14 benchmark output."""
import csv
import json

import numpy as np
import pytest

from backend.experiments import main as bench_main
from backend.metrics import headway_cv, passenger_metrics

NAN = float("nan")


def test_T13_hand_fixture():
    # window [100, 200), final cutoff 400, 2 stops
    arrival = [50, 100, 120, 150, 199, 200]       # pax 0 (warm-up) and 5 (after) excluded
    origin = [0, 0, 0, 1, 1, 1]
    boarded = [60, 130, 130, NAN, 260, 300]        # pax 3 never boarded
    alighted = [90, 230, NAN, NAN, 330, 350]       # pax 2 still onboard at cutoff
    denied = [0, 0, 1, 2, 0, 0]
    m = passenger_metrics(arrival, origin, boarded, alighted, denied, 100, 200, 400, 2)
    # waits: p1 30, p2 10, p3 censored 400-150=250, p4 61
    assert m["cohort"] == 4
    assert m["mean_wait_s"] == pytest.approx((30 + 10 + 250 + 61) / 4)
    assert m["censored_wait_count"] == 1
    assert m["left_behind_pax"] == 2 and m["denial_events"] == 3
    assert m["completion_rate"] == pytest.approx(0.5)          # p1, p4
    assert m["mean_journey_s"] == pytest.approx(((230 - 100) + (330 - 199)) / 2)
    assert m["mean_wait_completed_s"] == pytest.approx((30 + 61) / 2)
    # worst stop: stop0 (30+10)/2=20, stop1 (250+61)/2=155.5
    assert m["worst_stop_wait_s"] == pytest.approx(155.5)
    # at t=200: p3 waiting, p4 waiting (boards 260); p1, p2 onboard
    assert m["waiting_at_measure_end"] == 2 and m["onboard_at_measure_end"] == 2
    assert m["unfinished_at_drain_end"] == 2


def test_T13_empty_and_cv():
    assert passenger_metrics([10], [0], [20], [30], [0], 100, 200, 300, 1) == {"cohort": 0}
    assert headway_cv([[0, 10]], 0, 100) is None                       # too few
    assert headway_cv([[0, 100, 200, 300]], 0, 1000) == pytest.approx(0.0)
    cv = headway_cv([[0, 50, 200]], 0, 1000)
    assert cv == pytest.approx(np.std([50, 150]) / 100)


def test_T14_benchmark_rows(tmp_path):
    bench_main(["--seeds", "3", "--scenarios", "normal", "surge", "--out", str(tmp_path),
                "--workers", "1"])
    with open(tmp_path / "raw_results.csv") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2 * 3
    for sc in ("normal", "surge"):
        rs = [r for r in rows if r["scenario"] == sc]
        assert sorted(r["mode"] for r in rs) == ["fixed", "flowsync", "headway"]
        assert len({r["event_hash"] for r in rs}) == 1                 # matched worlds
        for r in rs:
            assert r["mean_wait_s"] not in ("", None) and float(r["mean_wait_s"]) > 0
    fixed = [r for r in rows if r["mode"] == "fixed"]
    assert all(r["holds"] == "0" for r in fixed)
    for name in ("experiment_config.json", "summary_metrics.csv", "event_manifest.json",
                 "evaluation_report.md"):
        assert (tmp_path / name).exists()
    meta = json.loads((tmp_path / "experiment_config.json").read_text())
    assert meta["n_runs"] == 6 and "DEVELOPMENT" in meta["seed_set"]
