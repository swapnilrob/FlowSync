**Version 1.0 \| WFEO Hackathon 2027 \| Challenge 3**

**Purpose:** A developer-ready specification for a simulation-first
public bus coordination prototype inspired by Dhaka. Build a working
system, compare three control strategies fairly, and record genuine
results. This is not a production transport control system.

# 1. Scope and acceptance

FlowSync uses simulated GPS and passenger counts to forecast demand,
detect service gaps and recommend safe bus holding or terminal dispatch
adjustments. An operator approves the action in the interactive demo;
the benchmark uses an explicitly documented automatic approval policy.
The same fleet, route and external events are used for each comparison.

| **ID**   | **Requirement**                                                         | **Priority** |
|----------|-------------------------------------------------------------------------|--------------|
| **FR01** | Load validated route, stops, fleet and demand data.                     | P0           |
| **FR02** | Simulate passenger arrivals, bus travel, alighting, boarding and dwell. | P0           |
| **FR03** | Support fixed timetable, conventional headway and FlowSync modes.       | P0           |
| **FR04** | Estimate demand and ETA using observations available at decision time.  | P0           |
| **FR05** | Generate explainable, feasible adaptive holding recommendations.        | P0           |
| **FR06** | Show moving buses, queues, metrics and scenario controls.               | P0           |
| **FR07** | Run repeatable matched experiments and export results.                  | P0           |
| **FR08** | Detect missing telemetry; fall back to safe scheduled operation.        | P0           |
| **FR09** | Approve or reject recommendations; revalidate before execution.         | P0           |
| **FR10** | Passenger view: next buses, occupancy and stale-data notice.            | P1           |
| **FR11** | Bangla/English toggle, verified geographic map and phone GPS demo.      | P2           |

**Definition of done:** A local web demo runs end to end, every
displayed metric comes from the simulator, all P0 tests pass, matched
results are exported, and the team can explain the controller.
Improvement is a hypothesis, not a release requirement; report
regressions honestly.

**Out of scope:** Real vehicle control, payments, account creation,
government integration, citywide optimization, parking, healthcare
dispatch, deep learning and production GPS hardware. No external API key
or GPU is required for the core demo.

# 2. Architecture and repository

**Stack:** Python 3.11, FastAPI, Pydantic, NumPy, pytest, React + Vite,
Recharts, optional Leaflet/OpenStreetMap. Use JSON/CSV input and an
in-memory single-process simulation; persist experiment files locally.
Use REST polling every 0.5–1 second; no WebSocket or database required
for MVP.

**Data flow:** route/config + pre-generated external events → simulation
truth → telemetry adapter → observed state → forecast/controller →
safety gate → approved action → simulation. The metrics engine reads
truth; the controller must never do so. FastAPI publishes observed state
and separately labelled simulation metrics to React.

> FlowSync/  
> README.md AGENTS.md SRS.md  
> data/ config.json stops.json  
> segments.json demand_profiles.csv  
> backend/ \_\_init\_\_.py main.py  
> schemas.py config.py simulator.py  
> events.py telemetry.py forecasting.py  
> controllers.py optimizer.py metrics.py  
> experiments.py service.py requirements.txt  
> tests/ test_sim.py test_control.py  
> test_api.py test_experiments.py  
> frontend/ package.json src/  
> src/ App.jsx api.js  
> pages/ components/  
> results/ .gitkeep

Use absolute Python imports (backend.simulator) and run from repository
root. Freeze the schemas and API first; frontend may use a
contract-shaped fixture until integration, visibly marked MOCK. Remove
fixture fallback in the recorded demo.

# 3. Team ownership and integration gates

| **Owner**              | **Files / deliverables**                                    | **Handoff**                                                |
|------------------------|-------------------------------------------------------------|------------------------------------------------------------|
| **M1: data**           | data/, config.py, events.py; route provenance and scenarios | Validated files and seeded event fixture                   |
| **M2: simulation/API** | schemas.py, simulator.py, telemetry.py, service.py, main.py | Deterministic engine, state API and approval gate          |
| **M3: intelligence**   | forecasting.py, controllers.py, optimizer.py                | Pure controller functions and unit tests                   |
| **M4: UI**             | frontend/                                                   | Live state, controls, map, recommendation cards and charts |
| **M5: evaluation**     | metrics.py, experiments.py, tests/, README, results/        | Benchmarks, test report and local demo                     |

**Merge order:** contracts + data → simulator/telemetry → controllers →
API/UI → metrics and final QA. Members work in parallel using feature
branches and small PRs; M2 owns schema changes, M5 reviews acceptance
tests. Never overwrite another member's files without coordination.

**Compressed schedule (elapsed team time, not person-hours):** Hour 0–1
contracts; 1–4 data, core engine, mock UI and controller unit tests; 4–7
integrate controller and API; 7–10 benchmark and fix; 10–12 record
stable local demo. Aggressive target; cut P2 then P1 features if behind.
Reserve additional time for the final video and submission. Do not rely
on cloud deployment.

# 4. Data contracts and assumptions

All operational quantities below are synthetic. Use a circular,
one-direction, 12-stop schematic inspired by Mirpur–Banani; only use
real coordinates if verified. Route geometry may use normalized x/y
positions on a schematic. Store provenance as synthetic or
verified_geometry and show it in UI.

| **Parameter**                  | **Initial value**                                   |
|--------------------------------|-----------------------------------------------------|
| **Fleet / capacity**           | 20 buses / 50 passengers each                       |
| **Travel time**                | 240–360 seconds per segment                         |
| **Simulation clock**           | 5-second steps; 4-hour measured period              |
| **Warm-up**                    | 30 minutes, excluded from arrival cohort            |
| **Drain period**               | Up to 60 minutes, no new arrivals after measurement |
| **Control interval / horizon** | 60 seconds / 15 minutes                             |
| **Holding**                    | 0, 30, 60, 90 seconds; max 90 per visit             |
| **Seed / default mode**        | 42 / fixed                                          |

Target headway H = nominal round-trip seconds / fleet size, rounded to a
5-second step. Include nominal dwell and terminal turnaround in
round-trip calculation. Initialize buses evenly spaced along the loop
with empty onboard lists, then warm up. Never spawn new buses.

> {  
> "fleet_size": 20, "capacity": 50, "step_s": 5,  
> "warmup_s": 1800, "measure_s": 14400,  
> "drain_s": 3600, "control_interval_s": 60,  
> "horizon_s": 900, "max_hold_s": 90,  
> "seed": 42, "scenario": "rush", "mode": "fixed",  
> "approval_mode": "manual"  
> }

| **Dataset**             | **Required fields / validation**                                                                                                                    |
|-------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| **stops.json**          | stop_id, name, order, x, y, control_point; optional lat/lon together; unique IDs, contiguous orders 0–11. S01 terminal; S04 and S08 control points. |
| **segments.json**       | from_stop, to_stop, distance_km, travel_s; positive values; one directed segment to next stop, final wraps to S01.                                  |
| **demand_profiles.csv** | stop_id, minute_start, arrivals_per_minute; nonnegative rate; one row per stop and 15-minute bucket, covering warm-up and measure.                  |
| **config.json**         | Keys above; positive step and durations divisible by step; mode/scenario enum; fleet and capacity bounded.                                          |

Example stop: {"stop_id":"S01","name":"Mirpur
(modeled)","order":0,"x":0.1,"y":0.2,"control_point":true}. Example
segment: S01 → S02, 1.0 km, 300 s. Use a synthetic rate of 1–3
arrivals/minute/stop initially; tune only on development scenarios.
Every destination is a downstream stop 1–5 stops away, wrapping around
the loop. Do not assume all passengers ride to the terminal.

# 5. External events and state model

Pre-generate immutable events by seed BEFORE running any strategy. Use
independent RNG streams for arrivals, OD assignments, disruption and
telemetry availability. Passenger IDs, arrival times, destinations,
traffic time-bucket multipliers and outage windows are identical across
modes. Save the event hash for verification. The controller may observe
present conditions, not the future event list.

| **Scenario** | **Synthetic event configuration**                                |
|--------------|------------------------------------------------------------------|
| **normal**   | Demand profile and nominal travel times; small seeded variation. |
| **rush**     | 1.5× arrival rate during middle 90 minutes of measurement.       |
| **traffic**  | 1.8× segment travel time on S05→S06 for 30 min.                  |
| **surge**    | 2.5× demand at S07 for 15 min.                                   |
| **gps**      | BUS003 and BUS007 telemetry missing for 10 min.                  |

Use fixed time windows relative to measurement start; store exact
start/end in config and event manifest. Events may overlap only in
explicitly named combined scenarios. Travel multiplier sampled from
current segment/time at entry; hold it until arrival. A simplified
simulation may allow overtaking; document this limitation.

| **Entity**         | **Required state**                                                                                                                                                         |
|--------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **Bus truth**      | bus_id, segment_index, progress (0–1), phase (travel/dwell/hold), remaining_s, onboard_ids, last_stop, next_stop, hold_used_s, visit_id, distance_km, next_terminal_slot_s |
| **Passenger**      | passenger_id, origin_id, destination_id, arrival_s, boarded_s/null, alighted_s/null, status (waiting/onboard/completed), denied_count                                      |
| **Stop**           | stop_id, FIFO queue of passenger IDs, recent arrival/departure timestamps, last arrival_s                                                                                  |
| **Telemetry**      | bus_id, observed_at_s, last-known segment/progress, occupancy, freshness_s, stale flag                                                                                     |
| **Recommendation** | id, bus_id, visit_id, action, hold_s, created_s, expires_s, confidence, predicted cost, reason, status                                                                     |

Store ground truth separately from observed state. Stop arrival counts
are aggregate observations, not personally identifying records. During
outages, retain last known bus telemetry and mark stale. Use one
consistent unit system: time in seconds, distance in km, demand in
passengers/minute; convert only for display.

# 6. Simulator implementation

Build the engine without HTTP or React first. Simulation.step() advances
exactly one tick; snapshot() returns read-only data; apply_action()
revalidates a recommendation. Initialize all buses on valid segments.
Count incremental distance, not the full segment at every tick.

> \# Pseudocode: implement in backend/simulator.py  
> for tick in range(0, end_s, step_s):  
> inject_arrivals(events_at(tick))  
> for bus in stable_bus_id_order:  
> advance_travel_or_dwell(bus, step_s)  
> if bus.just_arrived:  
> alight_destination_passengers(bus)  
> board_fifo_until_capacity(bus)  
> set_dwell(bus, base=10, board_s=2, alight_s=1.5)  
> observed = telemetry.publish(tick, buses, stops)  
> if tick % 60 == 0 or eligible_departure_event():  
> propose_action(observed, forecast_history)  
> process_approved_actions()  
> for bus in stable_bus_id_order:  
> if bus.ready_to_depart:  
> enforce_terminal_schedule_if_applicable(bus)  
> apply_approved_hold_if_valid(bus)  
> depart_when_ready(bus)  
> metrics.record(tick, truth)

**Event order:** Arrivals enter FIFO before boarding on the same tick.
On stop entry, alight first, then board once; arrivals during dwell wait
for another bus in the simplified model. Record denied boarding only
once per passenger/bus visit, not every tick. Dwell = 10 + 2B + 1.5A
seconds, rounded up to tick. Holding adds time after dwell; no further
boarding during hold. Do not decrement two phases for one tick. Terminal
turnaround: add 20 seconds before departure. Define tick-boundary event
timestamps consistently; use stable ordering for simultaneous buses. At
the start of each eligible visit, reset hold_used_s.

**Fixed schedule:** assign each bus a staggered terminal slot, repeating
every nominal cycle. At terminal, depart no earlier than its current
slot and actual readiness; if late, depart when ready, then advance its
slot by nominal cycles until the next slot is after departure. No
speed-up or teleporting. All modes use the same initial state and
terminal slot policy; adaptive mode can add a bounded hold at terminal
or authorized stops. No extra vehicle dispatch in MVP.

**Controller integration:** evaluate only buses at authorized stops that
will be ready soon or are ready now. Hold proposal must reference a
visit; prevent departure before a pending manual decision only if the
bus is naturally dwelling (do not pause service implicitly). UI may
pause simulation to review; expired proposals are rejected. Auto
approval for benchmarks occurs in the same tick. Evaluate at control
ticks and optionally at eligible departure events, identically for both
adaptive modes.

# 7. Forecasting and control logic

Maintain one-minute observed arrivals by stop. EWMA update: rate_hat =
0.4 × latest_rate + 0.6 × previous_rate_hat. Initialize from historical
synthetic profiles known before the run. Forecast next 15 minutes as a
blend of EWMA and known time-of-day profile (e.g., 70/30). Do not train
on or reveal future realized arrivals. Evaluate forecast error on
observed, held-out intervals.

ETA for a bus to a stop = remaining segment travel + predicted
subsequent segments + estimated dwell + known hold/terminal wait. ETA
uses last observed position, nominal segment time or currently observed
traffic estimate, and recent dwell. Do not publish precise ETA if
telemetry is stale; mark unavailable or approximate. Headway is
difference between sorted predicted arrival times at a common downstream
stop, not the geographic distance between buses.

**Mode A: fixed.** No discretionary holding; obey terminal slots.

**Mode B: conventional headway.** At authorized control points, estimate
front and rear gaps at the same downstream stop. If front gap \< 0.5H
and rear gap \> front gap, propose min(90, max(0,
(rear_gap-front_gap)/2)) seconds, rounded down to 5 s. Reject if rear
gap becomes too small, or any safety rule fails. Uses no demand
forecast; same action limits and telemetry as FlowSync.

**Mode C: FlowSync.** Enumerate no action and 30/60/90-second holds for
eligible buses, including terminal departures. Evaluate one action at a
time over a 15-minute approximate rollout using ONLY observed state,
estimated onboard counts, current queues and forecast demand. Do not
clone truth or future events. In rollout, use expected arrivals
(fractional counts permitted), estimate alighting from the documented OD
distribution, predict dwell, and process capacity-limited boarding.
Forecast all buses; compare costs at same horizon. Replan at next
control interval.

| **Objective component**                               | **Normalization (initial scales)**            |
|-------------------------------------------------------|-----------------------------------------------|
| **W: total predicted queue passenger-seconds**        | H × max(1, initial queue + expected arrivals) |
| **Hvar: mean squared relative headway error**         | mean(((gap-H)/H)^2); dimensionless            |
| **C: final predicted unserved queue**                 | max(1, initial queue + expected arrivals)     |
| **D: additional onboard passenger-seconds from hold** | H × max(1, estimated onboard total)           |

Cost J = 0.40 W + 0.25 Hvar + 0.25 C + 0.10 D, after normalization.
These weights are initial hyperparameters. Count queue passenger-seconds
over the horizon (integral of queue length); include remaining queues to
avoid rewarding unserved passengers. Compute headway on monitored stops
with enough predicted arrivals; document missing-gap handling. If no
trustworthy gap exists, use no action or fallback. Require an
improvement over no action of at least 0.01 cost units. Ties: prefer no
action, shorter hold, then stable bus ID.

> \# Pure controller: no I/O, no future events, no truth.  
> def choose_action(observed, forecast, config):  
> if confidence(observed) \< 0.50:  
> return no_action("scheduled fallback")  
> if confidence(observed) \< 0.80:  
> return safe_headway_action(observed, config)  
> feasible = enumerate_safe_holds(observed, config)  
> baseline = rollout_cost(observed, forecast, no_action())  
> ranked = \[(rollout_cost(observed, forecast, a), a)  
> for a in feasible\]  
> return best_if_improves(ranked, baseline, margin=0.01)

**Safety gate:** Bus exists; authorized stop; current visit matches; bus
not moving; hold is nonnegative, within 90-second cumulative limit; no
duplicate action per visit; predicted rear gap after hold ≥ 0.5H when
estimable; no predicted downstream service gap worsens beyond 1.5H (if
already above limit, do not worsen). No new bus, unsafe speed or action
on stale bus telemetry. Recheck at approval time against current true
eligibility only, not future truth. If no feasible action, continue
normal schedule. These are simulation safeguards, not real-world safety
certification.

# 8. Confidence and recommendation lifecycle

Use a deterministic heuristic, not a calibrated probability. GPS
coverage = fraction of buses with update age ≤30 simulated seconds;
count coverage = fraction of stops reporting in last 60 seconds. Quality
= 0.7 × GPS coverage + 0.3 × count coverage. Additionally, any candidate
and its immediate neighboring buses must have fresh GPS; otherwise fall
back for that candidate. Use quality ≥0.80 for full control, 0.50–0.79
for conservative headway, below 0.50 for scheduled mode. If GPS for a
candidate is missing, no holding on that candidate. A local outage can
trigger candidate fallback even if global score stays high.

Recommendation statuses: pending → approved/executed, rejected, expired
or blocked. Set expiry to min(created+60s, end of eligible visit). Use
UUID or deterministic counter scoped to run_id. Approval is idempotent;
never apply twice. Manual demo permits pause and review. Benchmark uses
automatic approval with the same safety checks, and logs the policy. A
rejected/expired recommendation has zero impact. UI labels stale
positions and shows the fallback reason.

# 9. API contract (FastAPI)

All endpoints under /api. JSON snake_case, simulation time integer
seconds. GET calls never advance simulation. A single background loop
owns clock advancement; serialize mutations with a lock. Run one Uvicorn
worker. Pause freezes time; reset cancels previous loop, creates new
run_id and clears recommendations. Scenario/mode changes require reset
unless explicitly using the live demo switch; matched experiments always
use fresh runs.

| **Method & path**                      | **Input → output**                                 |
|----------------------------------------|----------------------------------------------------|
| **GET /health**                        | → {status: "ok"}                                   |
| **GET /routes**                        | → route, stops, segments, provenance               |
| **POST /simulation/reset**             | config → state with new run_id                     |
| **POST /simulation/start**             | {speed: 1/5/10/50} → status                        |
| **POST /simulation/pause**             | → status                                           |
| **POST /simulation/mode**              | {mode} → state; logged live switch, not benchmark  |
| **POST /simulation/scenario**          | {scenario} → reset state; paused                   |
| **POST /simulation/disruption**        | {kind, duration_s} → event ID; live demo only      |
| **GET /simulation/state**              | → current snapshot; observed buses + truth metrics |
| **GET /recommendations**               | → list for current run                             |
| **POST /recommendations/{id}/approve** | → updated recommendation; 409 if stale             |
| **POST /recommendations/{id}/reject**  | → updated recommendation                           |
| **GET /passenger/eta?stop_id=S01**     | → next arrivals and occupancy/staleness            |
| **POST /experiments/run**              | {scenarios, seeds} → job_id; background execution  |
| **GET /experiments/{job_id}**          | → status, progress, summary/results when complete  |

State response example (illustrative fixture only):

> {  
> "run_id": "run-001", "sim_time_s": 1900,  
> "mode": "flowsync", "status": "paused",  
> "source": "synthetic_simulation", "confidence": 0.91,  
> "buses": \[{"bus_id":"BUS007","segment_index":3,  
> "progress":0.4,"occupancy":24,"capacity":50,  
> "observed_at_s":1900,"stale":false}\],  
> "stops": \[{"stop_id":"S04","queue_count":12}\],  
> "metrics": {"mean_wait_s":null,"waiting_count":12,  
> "served_count":0}, "pending_recommendations": \[\]  
> }

Use null for undefined metrics, not zero. Pydantic validates enum,
ranges and required keys. Return 404 for unknown IDs, 409 for invalid
state or stale approval, 422 for validation errors. Allow local frontend
origin via CORS. Do not expose secrets, personal data or actual vehicle
control. Background benchmark runs independent simulator instances,
never modifies live state. If job threading is too much, run CLI
benchmarks and serve saved results instead; clearly label this fallback.

# 10. Frontend implementation instructions

Use a single-page dashboard first, with tabs for Simulation, Passenger
and Results. React state is derived from API snapshots; no independently
invented bus positions. Interpolate marker movement visually only
between observed snapshots; never animate stale positions as real
telemetry. Display source label SIMULATION at all times.

| **Area**            | **Required elements**                                                    |
|---------------------|--------------------------------------------------------------------------|
| **Top bar**         | FlowSync name, mode, sim clock, source label, running/paused badge       |
| **Controls**        | Start/pause/reset, speed, mode selector, scenario and disruption buttons |
| **Route map**       | 12 stops, bus markers, queue/occupancy indicators, stale marker styling  |
| **Recommendations** | Bus ID, hold seconds, rationale, confidence, approve/reject, expiry      |
| **KPIs**            | Mean wait (or N/A), waiting count, served count, headway variability     |
| **Results**         | Three strategy comparison, scenario/seed count, download CSV             |
| **Passenger (P1)**  | Stop selector, next two ETAs, occupancy, stale/no-service notice         |

Use a schematic SVG map as the default (offline, fast, accurate to
modeled geometry). Leaflet is optional when verified geographic
coordinates are available; include map attribution. Use deep navy +
teal, amber warning, accessible contrast and text labels (not color
alone). Add clear error, loading, empty and disconnected states. Poll
only while active; stop on unmount; display last update and retry. No
login or payments.

# 11. Evaluation protocol and outputs

Generate matched scenarios before running modes. Start each mode from
identical initialized state and seed. Use development seeds 1–5 for
tuning, held-out seeds 101–110 for final runs. Five scenarios × ten
held-out seeds × three modes = 150 runs; if time is short, use three
held-out seeds per scenario (45 runs) and disclose count. Use same
policies and observation constraints. Save config, event hash, mode and
seed with each run. Never cherry-pick results.

Define measurement cohort as passengers arriving during the four-hour
measurement window. During drain, stop new arrivals; let queued/onboard
passengers finish for up to 60 minutes. Record unserved at measurement
cutoff and after drain. Use same duration for each mode. Include
passengers still waiting in capped waiting metric at final cutoff;
report completed-only waiting separately. Exclude warm-up arrivals from
passenger cohort metrics, not from simulation dynamics.

| **Metric**                 | **Definition**                                                                                                |
|----------------------------|---------------------------------------------------------------------------------------------------------------|
| **Mean / P95 wait**        | Boarded: boarded_s − arrival_s; unboarded: cutoff_s − arrival_s (capped lower bound). Report count censored.  |
| **Mean completed journey** | alighted_s − arrival_s for completed cohort; report completion rate.                                          |
| **Headway CV**             | SD / mean of consecutive departures at monitored stops within measurement; null if insufficient observations. |
| **Left behind**            | Unique cohort passengers denied at least once; report denial events separately.                               |
| **Unserved / unfinished**  | Waiting count and onboard count at measurement cutoff and drain cutoff.                                       |
| **Vehicle km**             | Sum incremental distance in measurement window; same fleet.                                                   |
| **Worst stop**             | Maximum cohort mean capped wait across stops with arrivals.                                                   |
| **Holding delay**          | Sum onboard count × actual discretionary hold seconds.                                                        |

Report mean and standard deviation across seeds and paired differences
versus A and B. Improvement % = (baseline − FlowSync)/baseline × 100 for
lower-is-better metrics; null if baseline zero. No fabricated
fuel/emissions savings. If desired, show estimated emissions only with
documented factors and assumptions, not as measured output.

> results/  
> experiment_config.json \# settings + provenance  
> raw_results.csv \# one row per seed/scenario/mode  
> summary_metrics.csv \# aggregates and paired comparisons  
> event_manifest.json \# seed/hash and scenario windows  
> evaluation_report.md \# limitations, trade-offs and findings

# 12. Verification and release tests

| **Test**                 | **Expected result**                                                           |
|--------------------------|-------------------------------------------------------------------------------|
| **T01 data validation**  | Missing stop, invalid capacity or broken loop rejected.                       |
| **T02 conservation**     | generated = waiting + onboard + completed, no duplicate IDs.                  |
| **T03 capacity/FIFO**    | Occupancy never \>50; full bus leaves remaining passengers queued.            |
| **T04 dwell/travel**     | Nonnegative durations; no skipped stops or double advancement.                |
| **T05 repeatability**    | Same seed/config/mode yields identical metrics and event hash.                |
| **T06 matched input**    | A/B/C share identical external event manifest.                                |
| **T07 hold constraints** | Reject unauthorized stop, moving bus, stale visit and \>90s.                  |
| **T08 approval**         | Approve once; reject/expire never applies; duplicate safe.                    |
| **T09 outage**           | Missing GPS becomes stale; affected candidate cannot hold.                    |
| **T10 leakage**          | Controller receives observed state only; no future event access.              |
| **T11 API**              | Reset/start/pause and invalid request behavior; GET has no clock side effect. |
| **T12 frontend**         | Bus markers and metrics match API; disconnected state visible.                |
| **T13 metrics**          | Hand-calculated small fixture matches wait, denied and censor counts.         |
| **T14 benchmark**        | Three mode rows per scenario/seed; no placeholder metrics.                    |

Nonfunctional requirements: reproducible seed-based runs, local
execution on ordinary laptops, readable error messages, no hardcoded
achieved results, consistent units, single-owner simulation state, and
an offline map fallback. Target UI refresh ≤2 wall-clock seconds
locally; record actual benchmark runtime instead of promising a
performance figure.

# 13. Setup, development and demonstration

From repository root, after files are implemented:

> python -m venv .venv  
> \# Windows PowerShell: .venv\Scripts\Activate.ps1  
> \# macOS/Linux: source .venv/bin/activate  
> python -m pip install -r backend/requirements.txt  
> python -m pytest backend/tests -q  
> python -m uvicorn backend.main:app --port 8000

In a second terminal:

> cd frontend  
> npm install  
> npm run dev

Set VITE_API_BASE_URL=http://localhost:8000/api. Open localhost:5173;
API documentation at localhost:8000/docs. Requirements: fastapi,
uvicorn, pydantic, numpy, pytest, httpx; pin tested versions after
integration. Install React, Recharts and optional Leaflet through npm;
commit lockfile. Use npm run build to verify production compilation. CLI
benchmark contract to implement: python -m backend.experiments --seeds
101 102 103 --scenarios normal rush traffic surge gps --out results.

**Demo sequence:** reset fixed mode with seed 42; start accelerated
playback; introduce disruption or use preconfigured traffic scenario;
show service gaps; pause and switch to FlowSync for a live
demonstration; approve a feasible hold; resume; trigger GPS outage and
show fallback; open precomputed matched benchmark results. The live
switch is a demonstration, NOT a fair benchmark. Compare fresh matched
runs for scientific claims. Keep a local recording and saved CSV; cloud
is optional.

# 14. Instructions for Claude Code / Codex

Place this Markdown specification at repository root as SRS.md and
create AGENTS.md referencing it. Each member gives their agent the
relevant task below. Agent must inspect existing files first, make a
small implementation plan, edit only owned files, run tests, and report
commands/results. Do not let agents independently invent competing
schemas.

> Read SRS.md in full. Treat P0 requirements and API/data  
> contracts as authoritative. Implement ONLY my assigned  
> module. Reuse shared schemas and do not silently change  
> interfaces. Start with failing tests, implement the minimum  
> working feature, run tests, and report changed files,  
> commands, failures and remaining gaps. Never fabricate  
> simulation outputs, geographic data, or achieved metrics.  
> Keep all operations local and reproducible; no paid APIs.

| **Member** | **First agent task**                                                                                   | **Acceptance gate**                         |
|------------|--------------------------------------------------------------------------------------------------------|---------------------------------------------|
| **M1**     | Create validated 12-stop loop, fleet config, demand CSV and deterministic external event generator.    | Schema validation, same seed same manifest. |
| **M2**     | Implement state models, step loop, FIFO boarding, dwell, terminal schedule, telemetry and API.         | T01–T06, T11; state endpoint works.         |
| **M3**     | Implement observed-state forecast, ETA, headway controller and candidate rollout with safety/fallback. | T07–T10; no truth/future input.             |
| **M4**     | Implement React dashboard using shared API fixture, then connect live API.                             | T12; real state and controls.               |
| **M5**     | Implement metric calculations, paired benchmark CLI, test suite and runbook.                           | T13–T14; actual CSV and report.             |

**Final integration prompt:** Inspect repository against SRS, run all
tests and build, fix contract mismatches without expanding scope, run
matched held-out experiments, export real results, and document any
unimplemented P0 features. Do not claim completion if tests fail.
Preserve reproducible configuration and seed manifests.

# 15. Submission checklist

☐ P0 features run locally; code committed and install instructions
tested.

☐ Fixed, headway and FlowSync runs use identical exogenous events.

☐ Safety and missing-data tests pass; recommendation approval
demonstrated.

☐ All metrics computed from simulation; synthetic source label visible.

☐ Actual CSV, experiment configuration, charts and limitations included.

☐ No claim of operator partnership or real-world deployment without
evidence.

☐ Five-minute video shows only implemented functionality and verified
results.

**Engineering message:** Better journeys, same buses, smarter decisions.
Demonstrate the algorithm, not just the interface.
