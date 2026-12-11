"""Single-owner live simulation service (SRS 9).

One SimulationService holds the live run. A background ticker (main.py)
advances the clock only while status == "running"; every mutation and read
goes through one lock, and GET calls never advance time.

The live demo may switch mode or inject disruptions mid-run. Those runs are
flagged `live_modified` and are NOT a fair benchmark; matched comparisons
come from experiments.py (fresh runs on identical worlds).
"""
from __future__ import annotations

import csv
import itertools
import threading
import uuid
from pathlib import Path

import numpy as np

from backend.config import load_config, load_route
from backend.controllers import ControlLoop, StaleRecommendation
from backend.events import Window, generate_events
from backend.experiments import run_world, summarise
from backend.forecasting import eta_to_stop
from backend.metrics import headway_cv
from backend.simulator import COMPLETED, ONBOARD, WAITING, Simulation

RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"


class ServiceError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


class SimulationService:
    def __init__(self):
        self.lock = threading.RLock()
        self.route = load_route()
        self._runs = itertools.count(1)
        self.jobs: dict[str, dict] = {}
        self.reset()

    # ------------------------------------------------------------ lifecycle
    def reset(self, seed: int = 42, scenario: str = "rush", mode: str = "fixed",
              approval_mode: str = "manual", pause_on_recommendation: bool = True) -> dict:
        with self.lock:
            self.cfg = load_config(seed=seed, scenario=scenario, mode=mode, approval_mode=approval_mode)
            self.events = generate_events(self.route, self.cfg)
            self.run_id = f"run-{next(self._runs):03d}"
            self.loop = ControlLoop(self.route, self.cfg, run_id=self.run_id)
            self.sim = Simulation(self.route, self.cfg, self.events, controller=self.loop)
            self.sim.step()                       # tick 0 so telemetry exists
            self.status = "paused"
            self.speed = 50
            self.pause_on_recommendation = pause_on_recommendation
            self.paused_reason = ""
            self.live_modified = False
            self.log: list[dict] = [{"t": 0, "event": f"reset seed={seed} scenario={scenario} mode={mode}"}]
            self._acc = 0.0
            self._seen_pending: set[str] = set()
            return self.state()

    def start(self, speed: int) -> dict:
        with self.lock:
            if self.sim.done:
                raise ServiceError(409, "run finished; reset first")
            self.speed, self.status, self.paused_reason = speed, "running", ""
            return self.status_dict()

    def pause(self, reason: str = "") -> dict:
        with self.lock:
            if self.status == "running":
                self.status = "paused"
            self.paused_reason = reason
            return self.status_dict()

    def status_dict(self) -> dict:
        return {"run_id": self.run_id, "status": self.status, "speed": self.speed,
                "sim_time_s": self.sim.t, "paused_reason": self.paused_reason}

    def advance_wall(self, wall_s: float) -> None:
        """Called by the background ticker."""
        with self.lock:
            if self.status != "running":
                return
            self._acc += self.speed * wall_s
            while self._acc >= self.cfg.step_s and self.status == "running":
                self._acc -= self.cfg.step_s
                self._step_once()

    def step(self, ticks: int) -> dict:
        with self.lock:
            if self.status == "running":
                raise ServiceError(409, "pause before stepping")
            for _ in range(ticks):
                if self.sim.done:
                    break
                self._step_once(manual=True)
            return self.state()

    def _step_once(self, manual: bool = False) -> None:
        self.sim.step()
        if self.sim.done:
            self.status = "finished"
            return
        new = [r for r in self.loop.book.pending() if r.id not in self._seen_pending]
        for r in new:
            self._seen_pending.add(r.id)
            self.log.append({"t": self.sim.t, "event": f"recommendation {r.id}: hold {r.bus_id} "
                                                       f"{r.hold_s}s at {r.stop_id}"})
        if new and self.pause_on_recommendation and self.loop.approval_mode == "manual" and not manual:
            self.status, self.paused_reason = "paused", "awaiting approval"

    # ------------------------------------------------------------ live demo
    def set_mode(self, mode: str) -> dict:
        with self.lock:
            if mode != self.loop.mode:
                self.log.append({"t": self.sim.t, "event": f"LIVE mode switch {self.loop.mode} -> {mode} "
                                                           "(demo only, not a benchmark)"})
                self.loop.mode = mode
                self.cfg = self.cfg.model_copy(update={"mode": mode})
                self.live_modified = True
            return self.state()

    def set_approval_mode(self, approval_mode: str) -> dict:
        with self.lock:
            self.loop.approval_mode = approval_mode
            self.log.append({"t": self.sim.t, "event": f"approval mode -> {approval_mode}"})
            return self.state()

    def disruption(self, kind: str, duration_s: int, segment_from: str, multiplier: float,
                   bus_ids: list[str]) -> dict:
        with self.lock:
            t = self.sim.t
            w = Window(t, t + duration_s)
            if kind == "traffic":
                if segment_from not in self.route.stop_ids:
                    raise ServiceError(404, f"unknown stop {segment_from}")
                seg = self.route.index_of(segment_from)
                self.events.traffic_override.append((seg, w, multiplier))
                what = f"traffic x{multiplier} on {segment_from}->{self.route.segments[seg].to_stop}"
            else:
                known = {b.bus_id for b in self.sim.buses}
                bad = [b for b in bus_ids if b not in known]
                if bad:
                    raise ServiceError(404, f"unknown bus {bad}")
                self.events.outages.extend((b, w) for b in bus_ids)
                what = f"GPS outage for {', '.join(bus_ids)}"
            eid = f"dis-{uuid.uuid4().hex[:6]}"
            self.live_modified = True
            self.log.append({"t": t, "event": f"LIVE disruption {eid}: {what} for {duration_s}s"})
            return {"event_id": eid, "kind": kind, "start_s": t, "end_s": t + duration_s,
                    "description": what}

    # ------------------------------------------------------------ recommendations
    def recommendations(self) -> list[dict]:
        with self.lock:
            return [r.to_dict() for r in self.loop.book.items.values()]

    def approve(self, rec_id: str) -> dict:
        with self.lock:
            try:
                rec = self.loop.book.approve(rec_id, self.sim)
            except KeyError:
                raise ServiceError(404, f"unknown recommendation {rec_id}") from None
            except StaleRecommendation as e:
                raise ServiceError(409, str(e)) from None
            self.log.append({"t": self.sim.t, "event": f"APPROVED {rec_id}: hold {rec.bus_id} {rec.hold_s}s"})
            self._resume_if_clear()
            return rec.to_dict()

    def reject(self, rec_id: str) -> dict:
        with self.lock:
            try:
                rec = self.loop.book.reject(rec_id, self.sim.t)
            except KeyError:
                raise ServiceError(404, f"unknown recommendation {rec_id}") from None
            self.log.append({"t": self.sim.t, "event": f"rejected {rec_id}"})
            self._resume_if_clear()
            return rec.to_dict()

    def _resume_if_clear(self) -> None:
        if self.paused_reason == "awaiting approval" and not self.loop.book.pending():
            self.status, self.paused_reason = "running", ""

    # ------------------------------------------------------------ views
    def _phase(self) -> str:
        t, c = self.sim.t, self.cfg
        return "warmup" if t < c.measure_start_s else "measurement" if t < c.measure_end_s else "drain"

    def _live_metrics(self) -> dict:
        s, ev = self.sim, self.events
        n = s._next_pax
        a = ev.arrival_s[:n].astype(float)
        b = s.p_boarded[:n]
        boarded = ~np.isnan(b)
        st = s.p_status[:n]
        return {
            "mean_wait_s": round(float((b - a)[boarded].mean()), 1) if boarded.any() else None,
            "waiting_count": int((st == WAITING).sum()),
            "onboard_count": int((st == ONBOARD).sum()),
            "served_count": int((st == COMPLETED).sum()),
            "left_behind_events": int(s.denial_events),
            "headway_cv": headway_cv(s.departures, 0, s.t),
            "holds": len(s.hold_log),
            "label": "simulation truth (evaluation only, not visible to controller)",
        }

    def state(self) -> dict:
        with self.lock:
            obs = self.loop.obs
            buses = []
            for o in obs.buses:
                stop_name = self.route.stops[o.segment_index].stop_id
                buses.append({"bus_id": o.bus_id, "segment_index": o.segment_index,
                              "progress": round(o.progress, 4), "at_stop": o.at_stop,
                              "stop_id": stop_name if o.at_stop else None,
                              "occupancy": o.occupancy, "capacity": self.cfg.capacity,
                              "observed_at_s": o.observed_at_s if o.observed_at_s >= 0 else None,
                              "freshness_s": o.freshness_s if o.observed_at_s >= 0 else None,
                              "stale": o.stale})
            holding = {b.bus_id: b.remaining_s for b in self.sim.buses
                       if b.phase == "hold" and b.hold_kind == "control"}
            for b in buses:
                b["holding_s"] = holding.get(b["bus_id"])
            return {
                "run_id": self.run_id, "sim_time_s": self.sim.t, "phase": self._phase(),
                "end_s": self.cfg.end_s, "mode": self.loop.mode, "scenario": self.cfg.scenario,
                "seed": self.cfg.seed, "status": self.status, "speed": self.speed,
                "paused_reason": self.paused_reason, "approval_mode": self.loop.approval_mode,
                "source": "synthetic_simulation", "live_modified": self.live_modified,
                "headway_target_s": obs.headway_target_s,
                "confidence": round(obs.quality, 3), "gps_coverage": round(obs.gps_coverage, 3),
                "buses": buses,
                "stops": [{"stop_id": s.stop_id, "queue_count": s.queue_count}
                          for s in obs.stops],
                "metrics": self._live_metrics(),
                "pending_recommendations": [r.to_dict() for r in self.loop.book.pending()],
                "decisions": self.loop.decisions[-12:],
                "log": self.log[-15:],
                "scenario_window": self.events.windows or None,
            }

    def passenger_eta(self, stop_id: str) -> dict:
        with self.lock:
            if stop_id not in self.route.stop_ids:
                raise ServiceError(404, f"unknown stop {stop_id}")
            k = self.route.index_of(stop_id)
            obs = self.loop.obs
            rows = []
            for b in obs.buses:
                if b.observed_at_s < 0:
                    continue
                eta = eta_to_stop(self.route, self.cfg, b, k, obs.t, self.loop.tt)
                rows.append({"bus_id": b.bus_id, "eta_s": round(eta), "occupancy": b.occupancy,
                             "capacity": self.cfg.capacity, "stale": b.stale,
                             "last_seen_s_ago": b.freshness_s})
            rows.sort(key=lambda r: r["eta_s"])
            nxt = rows[:2]
            notice = None
            if not nxt:
                notice = "No service information available."
            elif all(r["stale"] for r in nxt):
                notice = "Live tracking unavailable for the next buses; times are estimates from the timetable."
            elif any(r["stale"] for r in nxt):
                notice = "Some bus positions are out of date; ETA may be less accurate."
            return {"stop_id": stop_id, "stop_name": self.route.stops[k].name, "sim_time_s": obs.t,
                    "queue_count": obs.stops[k].queue_count, "next": nxt, "notice": notice,
                    "source": "synthetic_simulation"}

    def route_info(self) -> dict:
        r = self.route
        return {"provenance": r.provenance, "terminal_stop_id": r.terminal_stop_id,
                "stops": [s.model_dump() for s in r.stops],
                "segments": [s.model_dump() for s in r.segments]}

    # ------------------------------------------------------------ results
    def saved_results(self) -> dict:
        p = RESULTS_DIR / "raw_results.csv"
        if not p.exists():
            raise ServiceError(404, "no saved results; run python -m backend.experiments")
        with open(p) as f:
            rows = [_num(r) for r in csv.DictReader(f)]
        summary, paired = summarise(rows)
        report = (RESULTS_DIR / "evaluation_report.md")
        cfgp = RESULTS_DIR / "experiment_config.json"
        import json
        return {"source": "saved CLI benchmark (results/)", "n_runs": len(rows),
                "seeds": sorted({r["seed"] for r in rows}),
                "scenarios": sorted({r["scenario"] for r in rows}),
                "summary": summary, "paired": paired,
                "config": json.loads(cfgp.read_text()) if cfgp.exists() else None,
                "report_md": report.read_text(encoding="utf-8") if report.exists() else None}

    def start_experiment(self, scenarios: list[str], seeds: list[int]) -> dict:
        job_id = f"job-{uuid.uuid4().hex[:8]}"
        job = {"job_id": job_id, "status": "running", "progress": 0.0,
               "total_worlds": len(scenarios) * len(seeds), "rows": [], "error": None}
        self.jobs[job_id] = job

        def work():
            try:
                worlds = [(sc, sd, ("fixed", "headway", "flowsync")) for sc in scenarios for sd in seeds]
                for i, w in enumerate(worlds, 1):
                    job["rows"] += run_world(w)          # independent instances; live run untouched
                    job["progress"] = round(i / len(worlds), 3)
                summary, paired = summarise(job["rows"])
                job.update(status="done", summary=summary, paired=paired)
            except Exception as e:                       # surface, never hide
                job.update(status="failed", error=repr(e))

        threading.Thread(target=work, daemon=True).start()
        return {"job_id": job_id, "status": "running"}

    def experiment(self, job_id: str) -> dict:
        job = self.jobs.get(job_id)
        if job is None:
            raise ServiceError(404, f"unknown job {job_id}")
        return job


def _num(r: dict) -> dict:
    out = {}
    for k, v in r.items():
        if v in ("", None):
            out[k] = None
            continue
        try:
            out[k] = int(v) if k in ("seed", "cohort", "holds") else float(v)
        except ValueError:
            out[k] = v
    return out
