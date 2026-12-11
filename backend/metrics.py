"""Evaluation metrics computed from simulation TRUTH (SRS 11).

Cohort = passengers whose arrival_s is inside the measurement window
[measure_start, measure_end). Warm-up passengers still affect dynamics but
are excluded here. Waiting for a passenger never boarded by the final
cutoff is censored at cutoff - arrival (a lower bound) and counted.
Undefined metrics are None, never 0.
"""
from __future__ import annotations

import math

import numpy as np

LOWER_IS_BETTER = ("mean_wait_s", "p95_wait_s", "mean_wait_completed_s", "mean_journey_s",
                   "worst_stop_wait_s", "left_behind_pax", "denial_events", "headway_cv",
                   "holding_delay_pax_s", "unserved_at_measure_end", "unfinished_at_drain_end")


def _f(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) else round(x, 4)


def passenger_metrics(arrival, origin, boarded, alighted, denied, measure_start: float,
                      measure_end: float, final_cutoff: float, n_stops: int) -> dict:
    arrival = np.asarray(arrival, float)
    boarded = np.asarray(boarded, float)
    alighted = np.asarray(alighted, float)
    origin = np.asarray(origin)
    denied = np.asarray(denied)
    m = (arrival >= measure_start) & (arrival < measure_end)
    n = int(m.sum())
    if n == 0:
        return {"cohort": 0}
    a, b, al, o, d = arrival[m], boarded[m], alighted[m], origin[m], denied[m]
    is_boarded = ~np.isnan(b) & (b <= final_cutoff)
    wait = np.where(is_boarded, b - a, final_cutoff - a)       # capped lower bound
    completed = ~np.isnan(al) & (al <= final_cutoff)
    worst = None
    for s in range(n_stops):
        ws = wait[o == s]
        if ws.size:
            worst = max(worst or 0.0, float(ws.mean()))
    waiting_at_me = int(((np.isnan(b)) | (b > measure_end)).sum())
    onboard_at_me = int(((b <= measure_end) & (np.isnan(al) | (al > measure_end))).sum())
    return {
        "cohort": n,
        "mean_wait_s": _f(wait.mean()),
        "p95_wait_s": _f(np.percentile(wait, 95)),
        "censored_wait_count": int((~is_boarded).sum()),
        "mean_wait_completed_s": _f((b - a)[completed].mean()) if completed.any() else None,
        "mean_journey_s": _f((al - a)[completed].mean()) if completed.any() else None,
        "completion_rate": _f(completed.mean()),
        "worst_stop_wait_s": _f(worst),
        "left_behind_pax": int((d > 0).sum()),
        "left_behind_rate": _f((d > 0).mean()),
        "denial_events": int(d.sum()),
        "unserved_at_measure_end": waiting_at_me + onboard_at_me,
        "waiting_at_measure_end": waiting_at_me,
        "onboard_at_measure_end": onboard_at_me,
        "unfinished_at_drain_end": int((~completed).sum()),
    }


def headway_cv(departures: list[list[float]], start: float, end: float) -> float | None:
    cvs = []
    for d in departures:
        d = np.asarray([x for x in d if start <= x < end])
        if d.size >= 3:
            h = np.diff(np.sort(d))
            if h.mean() > 0:
                cvs.append(h.std() / h.mean())
    return _f(np.mean(cvs)) if cvs else None


def compute_metrics(sim) -> dict:
    cfg, ev = sim.cfg, sim.events
    out = passenger_metrics(ev.arrival_s, ev.origin, sim.p_boarded, sim.p_alighted, sim.p_denied,
                            cfg.measure_start_s, cfg.measure_end_s, cfg.end_s, sim.n)
    out["headway_cv"] = headway_cv(sim.departures, cfg.measure_start_s, cfg.measure_end_s)
    out["vehicle_km"] = _f(sim.vehicle_km_measure)
    in_window = [h for h in sim.hold_log if cfg.measure_start_s <= h["t"] < cfg.measure_end_s]
    out["holds"] = len(in_window)
    out["holding_delay_pax_s"] = _f(sim.hold_delay_pax_s)
    return out
