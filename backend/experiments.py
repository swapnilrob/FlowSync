"""Matched benchmark (SRS 11, FR07).

    python -m backend.experiments --seeds 101-110 --scenarios all --out results

For every (scenario, seed) the external events are generated ONCE and the
three modes run on that identical world. Writes:
  results/experiment_config.json  settings, code version, provenance
  results/raw_results.csv         one row per scenario/seed/mode
  results/summary_metrics.csv     mean/sd per scenario+mode, paired diffs
  results/event_manifest.json     seed, event hash, scenario windows
  results/evaluation_report.md    findings, trade-offs, limitations
Development seeds 1-5 were used for tuning; report held-out seeds 101-110.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from backend.config import MODES, SCENARIOS, load_config, load_route, target_headway_s
from backend.controllers import ControlLoop
from backend.events import generate_events
from backend.metrics import LOWER_IS_BETTER, compute_metrics
from backend.simulator import Simulation

REPORT_METRICS = ["mean_wait_s", "p95_wait_s", "mean_journey_s", "worst_stop_wait_s",
                  "headway_cv", "left_behind_pax", "denial_events", "holding_delay_pax_s",
                  "vehicle_km", "holds", "completion_rate", "unserved_at_measure_end"]
# two-sided 95% t critical values by degrees of freedom
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306,
       9: 2.262, 10: 2.228, 12: 2.179, 15: 2.131, 20: 2.086, 30: 2.042, 49: 2.010}


def t95(df: int) -> float:
    keys = sorted(k for k in T95 if k <= df)
    return T95[keys[-1]] if keys else float("nan")


def run_world(args: tuple[str, int, tuple[str, ...]]) -> list[dict]:
    """Generate one world, run each mode on it. Returns one row per mode."""
    scenario, seed, modes = args
    route = load_route()
    rows = []
    base_cfg = load_config(scenario=scenario, seed=seed, approval_mode="auto")
    events = generate_events(route, base_cfg)
    for mode in modes:
        cfg = load_config(scenario=scenario, seed=seed, mode=mode, approval_mode="auto")
        t0 = time.perf_counter()
        loop = ControlLoop(route, cfg, run_id=f"{scenario}-{seed}-{mode}")
        sim = Simulation(route, cfg, events, controller=loop).run()
        m = compute_metrics(sim)
        rows.append({"scenario": scenario, "seed": seed, "mode": mode,
                     "event_hash": events.event_hash, "runtime_s": round(time.perf_counter() - t0, 3),
                     "forecast_mae_per_min": round(loop.fc.mae(), 4) if loop.fc.mae() else None,
                     **m})
    return rows


def _git_version() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=5).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _mean_sd(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return None, None
    return statistics.fmean(xs), (statistics.stdev(xs) if len(xs) > 1 else 0.0)


def summarise(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    scenarios = sorted({r["scenario"] for r in rows}, key=lambda s: SCENARIOS.index(s))
    modes = [m for m in MODES if any(r["mode"] == m for r in rows)]
    groups = scenarios + ["ALL"]
    summary, paired = [], []
    for sc in groups:
        sel = [r for r in rows if sc == "ALL" or r["scenario"] == sc]
        for mode in modes:
            rs = [r for r in sel if r["mode"] == mode]
            row = {"scenario": sc, "mode": mode, "n_runs": len(rs)}
            for k in REPORT_METRICS:
                mu, sd = _mean_sd([r.get(k) for r in rs])
                row[f"{k}_mean"] = None if mu is None else round(mu, 4)
                row[f"{k}_sd"] = None if sd is None else round(sd, 4)
            summary.append(row)
        if "flowsync" not in modes:
            continue
        for base in [m for m in modes if m != "flowsync"]:
            for k in REPORT_METRICS:
                diffs, b_vals, f_vals, wins = [], [], [], 0
                for r in sel:
                    if r["mode"] != "flowsync":
                        continue
                    b = next((x for x in sel if x["mode"] == base and x["seed"] == r["seed"]
                              and x["scenario"] == r["scenario"]), None)
                    if b is None or b.get(k) is None or r.get(k) is None:
                        continue
                    diffs.append(r[k] - b[k])
                    b_vals.append(b[k])
                    f_vals.append(r[k])
                    if k in LOWER_IS_BETTER:
                        wins += r[k] < b[k]
                    elif k == "completion_rate":
                        wins += r[k] > b[k]
                if not diffs:
                    continue
                n = len(diffs)
                md = statistics.fmean(diffs)
                sd = statistics.stdev(diffs) if n > 1 else 0.0
                half = t95(n - 1) * sd / math.sqrt(n) if n > 1 else None
                bm = statistics.fmean(b_vals)
                imp = (bm - statistics.fmean(f_vals)) / bm * 100 if (k in LOWER_IS_BETTER and bm) else None
                paired.append({"scenario": sc, "metric": k, "baseline": base, "n_pairs": n,
                               "baseline_mean": round(bm, 4), "flowsync_mean": round(statistics.fmean(f_vals), 4),
                               "mean_diff": round(md, 4),
                               "ci95_low": None if half is None else round(md - half, 4),
                               "ci95_high": None if half is None else round(md + half, 4),
                               "improvement_pct": None if imp is None else round(imp, 2),
                               "flowsync_better_in": (f"{wins}/{n}" if (k in LOWER_IS_BETTER
                                                      or k == "completion_rate") else "n/a")})
    return summary, paired


def _write_csv(path: Path, rows: list[dict]) -> None:
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def write_report(out: Path, rows, summary, paired, meta) -> None:
    def p(sc, base, k):
        return next((x for x in paired if x["scenario"] == sc and x["baseline"] == base
                     and x["metric"] == k), None)

    def fmt(x, nd=1):
        return "n/a" if x is None else f"{x:.{nd}f}"

    L = ["# FlowSync evaluation report", "",
         f"Generated {meta['generated_utc']} from code version `{meta['code_version']}`. "
         f"Seeds {meta['seeds']} ({meta['seed_set']}), scenarios {', '.join(meta['scenarios'])}, "
         f"{meta['n_runs']} runs. Target headway H = {meta['headway_target_s']} s, "
         f"fleet {meta['fleet_size']}, capacity {meta['capacity']}.", "",
         "**All data is synthetic.** The corridor is a schematic inspired by the "
         "Mirpur–Banani circular; results are simulation outputs, not field measurements.", "",
         "## Headline: FlowSync vs fixed schedule (A) and headway control (B)", "",
         "| Scenario | Mean wait A / B / C (s) | vs A | vs B | P95 wait vs A | Headway CV A → C | Better than A in |",
         "|---|---|---|---|---|---|---|"]
    for sc in meta["scenarios"] + ["ALL"]:
        s = {r["mode"]: r for r in summary if r["scenario"] == sc}
        if not s:
            continue
        wa, wb = p(sc, "fixed", "mean_wait_s"), p(sc, "headway", "mean_wait_s")
        pa = p(sc, "fixed", "p95_wait_s")
        name = "**all scenarios**" if sc == "ALL" else sc
        L.append(f"| {name} | {fmt(s.get('fixed', {}).get('mean_wait_s_mean'))} / "
                 f"{fmt(s.get('headway', {}).get('mean_wait_s_mean'))} / "
                 f"{fmt(s.get('flowsync', {}).get('mean_wait_s_mean'))} | "
                 f"{fmt(wa and wa['improvement_pct'])}% | {fmt(wb and wb['improvement_pct'])}% | "
                 f"{fmt(pa and pa['improvement_pct'])}% | "
                 f"{fmt(s.get('fixed', {}).get('headway_cv_mean'), 3)} → "
                 f"{fmt(s.get('flowsync', {}).get('headway_cv_mean'), 3)} | "
                 f"{wa['flowsync_better_in'] if wa else 'n/a'} seeds |")
    L += ["", "Improvement % = (baseline − FlowSync) / baseline × 100 (lower is better). "
          "Paired 95% confidence intervals on the per-seed differences are in `summary_metrics.csv`.", "",
          "## Trade-offs (report honestly)", ""]
    for sc in ["ALL"]:
        h = p(sc, "fixed", "holding_delay_pax_s")
        w = p(sc, "fixed", "mean_wait_s")
        j = p(sc, "fixed", "mean_journey_s")
        s = {r["mode"]: r for r in summary if r["scenario"] == sc}
        L.append(f"- FlowSync holds buses on average {fmt(s['flowsync']['holds_mean'], 1)} times per "
                 f"4-hour run (headway control: {fmt(s['headway']['holds_mean'], 1)}), adding "
                 f"{fmt(h and h['flowsync_mean'], 0)} passenger-seconds of onboard holding delay per run.")
        cohort = statistics.fmean(r["cohort"] for r in rows if r["mode"] == "flowsync")
        if w:
            saved = -w["mean_diff"] * cohort
            L.append(f"- Against that, waiting time saved vs fixed ≈ {saved:,.0f} passenger-seconds per run "
                     f"({-w['mean_diff']:.1f} s × {cohort:,.0f} passengers).")
        if j:
            L.append(f"- Net effect on complete journeys (wait + ride, including holds): "
                     f"{fmt(j['improvement_pct'])}% vs fixed (CI on difference "
                     f"{fmt(j['ci95_low'])} to {fmt(j['ci95_high'])} s).")
    L += ["- Vehicle-km is essentially unchanged (same fleet, same route); no fuel or emissions "
          "savings are claimed from this simulation.", "",
          "## Where FlowSync did not help", ""]
    losses = [x for x in paired if x["scenario"] != "ALL" and x["metric"] in
              ("mean_wait_s", "p95_wait_s", "mean_journey_s", "left_behind_pax")
              and x["improvement_pct"] is not None and x["improvement_pct"] < 0]
    if losses:
        for x in losses:
            L.append(f"- {x['scenario']}: {x['metric']} worse than {x['baseline']} by "
                     f"{-x['improvement_pct']:.1f}% (better in {x['flowsync_better_in']} seeds).")
    else:
        L.append("- No scenario-level regression in mean wait, P95 wait, journey time or "
                 "left-behind passengers vs either baseline. Individual seeds may still regress; see raw_results.csv.")
    L += ["", "## Method", "",
          "- Each scenario/seed world (passengers, destinations, traffic, GPS outages) is generated once "
          "and reused for all three modes (identical event hash).",
          "- Cohort: passengers arriving in the 4-hour measurement window after 30 min warm-up; "
          "60 min drain. Unboarded waits are censored at the final cutoff and counted.",
          "- A: fixed terminal timetable (with 240 s recovery). B: hold when the gap ahead < 0.5H, "
          "hold = (rear − front)/2, no demand forecast. C: FlowSync rollout over 15 min, choosing among "
          "0/30/60/90 s holds at S01, S04, S08, with confidence fallback. Same telemetry and safety limits for B and C.",
          "- FlowSync's improvement threshold was tuned on development seeds 1–5 only.", "",
          "## Limitations", "",
          "- Synthetic corridor, demand and traffic; not calibrated to field data.",
          "- Fluid look-ahead model assumes 1/3 of riders alight per stop (uniform 1–5 stop trips).",
          "- No boarding during holds; passengers arriving during dwell wait for the next bus; overtaking allowed.",
          "- Holding is the only control action; no stop-skipping, short-turning or fleet changes.",
          "- Benefits depend on drivers/conductors following approved holds.", ""]
    (out / "evaluation_report.md").write_text("\n".join(L), encoding="utf-8")


def parse_seeds(tokens: list[str]) -> list[int]:
    seeds = []
    for t in tokens:
        if "-" in t:
            a, b = t.split("-")
            seeds += list(range(int(a), int(b) + 1))
        else:
            seeds.append(int(t))
    return seeds


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="FlowSync matched benchmark")
    ap.add_argument("--seeds", nargs="+", default=["101-110"])
    ap.add_argument("--scenarios", nargs="+", default=["all"])
    ap.add_argument("--modes", nargs="+", default=list(MODES))
    ap.add_argument("--out", default="results")
    ap.add_argument("--workers", type=int, default=0, help="processes (0 = auto)")
    a = ap.parse_args(argv)
    seeds = parse_seeds(a.seeds)
    scenarios = list(SCENARIOS) if a.scenarios == ["all"] else a.scenarios
    for s in scenarios:
        if s not in SCENARIOS:
            ap.error(f"unknown scenario {s}")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    jobs = [(sc, sd, tuple(a.modes)) for sc in scenarios for sd in seeds]
    t0 = time.time()
    rows: list[dict] = []
    workers = a.workers or None
    if workers == 1:
        results = map(run_world, jobs)
    else:
        ex = ProcessPoolExecutor(max_workers=workers)
        results = ex.map(run_world, jobs)
    for i, rs in enumerate(results, 1):
        rows += rs
        print(f"[{i}/{len(jobs)}] {rs[0]['scenario']} seed {rs[0]['seed']}: " +
              "  ".join(f"{r['mode']}={r['mean_wait_s']}s" for r in rs), flush=True)
    rows.sort(key=lambda r: (SCENARIOS.index(r["scenario"]), r["seed"], MODES.index(r["mode"])))

    route, cfg = load_route(), load_config()
    meta = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "code_version": _git_version(), "seeds": seeds, "scenarios": scenarios,
            "seed_set": ("held-out evaluation seeds" if min(seeds) >= 100
                         else "DEVELOPMENT seeds - not for reporting"),
            "modes": a.modes, "n_runs": len(rows), "headway_target_s": target_headway_s(route, cfg),
            "fleet_size": cfg.fleet_size, "capacity": cfg.capacity,
            "data_provenance": route.provenance,
            "config": cfg.model_dump(exclude={"seed", "scenario", "mode", "approval_mode"}),
            "wall_time_s": round(time.time() - t0, 1)}
    summary, paired = summarise(rows)
    (out / "experiment_config.json").write_text(json.dumps(meta, indent=2))
    _write_csv(out / "raw_results.csv", rows)
    _write_csv(out / "summary_metrics.csv", summary + [{"": ""}] + paired)
    manifest = []
    for sc in scenarios:
        for sd in seeds:
            ev = generate_events(route, load_config(scenario=sc, seed=sd))
            manifest.append(ev.manifest())
    (out / "event_manifest.json").write_text(json.dumps(manifest, indent=2))
    write_report(out, rows, summary, paired, meta)
    print(f"done: {len(rows)} runs in {meta['wall_time_s']} s -> {out.resolve()}")


if __name__ == "__main__":
    main()
