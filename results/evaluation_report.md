# FlowSync evaluation report

Generated 2026-12-11T11:49:39+00:00 from code version `unknown`. Seeds [101, 102, 103, 104, 105, 106, 107, 108, 109, 110] (held-out evaluation seeds), scenarios normal, rush, traffic, surge, gps, 150 runs. Target headway H = 210 s, fleet 20, capacity 50.

**All data is synthetic.** The corridor is a schematic inspired by the Mirpur–Banani circular; results are simulation outputs, not field measurements.

## Headline: FlowSync vs fixed schedule (A) and headway control (B)

| Scenario | Mean wait A / B / C (s) | vs A | vs B | P95 wait vs A | Headway CV A → C | Better than A in |
|---|---|---|---|---|---|---|
| normal | 127.8 / 126.3 / 115.5 | 9.6% | 8.5% | 15.9% | 0.402 → 0.276 | 10/10 seeds |
| rush | 145.2 / 142.3 / 126.7 | 12.8% | 10.9% | 20.0% | 0.526 → 0.334 | 10/10 seeds |
| traffic | 135.7 / 136.7 / 120.6 | 11.1% | 11.8% | 18.7% | 0.491 → 0.343 | 10/10 seeds |
| surge | 128.2 / 125.7 / 116.2 | 9.3% | 7.5% | 15.5% | 0.407 → 0.288 | 10/10 seeds |
| gps | 127.8 / 126.7 / 115.6 | 9.5% | 8.7% | 15.6% | 0.402 → 0.279 | 10/10 seeds |
| **all scenarios** | 132.9 / 131.5 / 118.9 | 10.5% | 9.6% | 17.3% | 0.446 → 0.304 | 50/50 seeds |

Improvement % = (baseline − FlowSync) / baseline × 100 (lower is better). Paired 95% confidence intervals on the per-seed differences are in `summary_metrics.csv`.

## Trade-offs (report honestly)

- FlowSync holds buses on average 38.5 times per 4-hour run (headway control: 10.4), adding 47158 passenger-seconds of onboard holding delay per run.
- Against that, waiting time saved vs fixed ≈ 81,532 passenger-seconds per run (14.0 s × 5,822 passengers).
- Net effect on complete journeys (wait + ride, including holds): 1.2% vs fixed (CI on difference -16.2 to -12.5 s).
- Vehicle-km is essentially unchanged (same fleet, same route); no fuel or emissions savings are claimed from this simulation.

## Where FlowSync did not help

- No scenario-level regression in mean wait, P95 wait, journey time or left-behind passengers vs either baseline. Individual seeds may still regress; see raw_results.csv.

## Method

- Each scenario/seed world (passengers, destinations, traffic, GPS outages) is generated once and reused for all three modes (identical event hash).
- Cohort: passengers arriving in the 4-hour measurement window after 30 min warm-up; 60 min drain. Unboarded waits are censored at the final cutoff and counted.
- A: fixed terminal timetable (with 240 s recovery). B: hold when the gap ahead < 0.5H, hold = (rear − front)/2, no demand forecast. C: FlowSync rollout over 15 min, choosing among 0/30/60/90 s holds at S01, S04, S08, with confidence fallback. Same telemetry and safety limits for B and C.
- FlowSync's improvement threshold was tuned on development seeds 1–5 only.

## Limitations

- Synthetic corridor, demand and traffic; not calibrated to field data.
- Fluid look-ahead model assumes 1/3 of riders alight per stop (uniform 1–5 stop trips).
- No boarding during holds; passengers arriving during dwell wait for the next bus; overtaking allowed.
- Holding is the only control action; no stop-skipping, short-turning or fleet changes.
- Benefits depend on drivers/conductors following approved holds.
