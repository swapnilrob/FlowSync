# FlowSync

**Confidence-aware, demand-aware bus holding for crowded urban corridors.**
A simulation-first prototype for the **WFEO Hackathon 2027, Challenge 3: Smart, Digital & Data-Driven Transport**.

![FlowSync dashboard: live corridor, dispatcher recommendation and decision log](docs/dashboard.png)

> ⚠️ **All data in this repository is synthetic.** The corridor is a 12-stop schematic inspired by the Mirpur–Banani circular route in Dhaka. Stop positions, travel times and demand are modelled, not measured. Every result below is a simulation output, not a field measurement.

---

## The problem

On a busy loop route, buses do not stay evenly spaced. A bus that falls slightly behind meets more waiting passengers, so it dwells longer and falls further behind. Meanwhile the bus behind it finds empty stops and catches up. The result is **bus bunching**: two or three buses arrive together, followed by a long gap. Passengers wait longer, crowding gets worse, and people are left behind by full buses, even though the fleet and the timetable have not changed.

Agencies usually respond with a fixed timetable or simple headway rules. Neither one looks at where passengers are actually waiting, and neither handles missing or delayed GPS data safely.

## The idea

FlowSync is a **decision-support tool for a dispatcher**. It never controls a vehicle. It uses phone GPS from conductors and passenger counts at stops. When a bus reaches one of three authorised control points (S01, S04, S08), FlowSync asks one question: *should this bus wait 0, 30, 60 or 90 seconds before leaving?*

1. **Look ahead.** For each option, a fast model simulates the next 15 minutes of the corridor: queues growing at forecast demand, boarding up to capacity, dwell times, and the terminal timetable.
2. **Score.** Each option gets a cost: `J = 0.40·waiting + 0.25·headway irregularity + 0.25·passengers left waiting + 0.10·delay to riders on the held bus`.
3. **Check safety.** It never holds a moving bus, never holds outside a control point or beyond 90 s, never pulls the bus behind closer than 0.5 H, and never opens a gap ahead wider than 1.5 H.
4. **Check the data.** If GPS for the bus or either neighbour is stale (older than 30 s), FlowSync **falls back** and does nothing for that bus. If overall data quality drops below 0.8 it switches to conservative headway control, and below 0.5 to the plain timetable.
5. **Ask a human.** The dispatcher sees the recommendation with a plain-language reason and a confidence level, and approves or rejects it. Before a hold runs, it is checked again against the current state.

---

## Results

**150 matched runs:** 5 scenarios × 10 held-out seeds (101–110) × 3 strategies. For each scenario and seed, the world (every passenger's arrival and destination, traffic slowdowns and GPS outages) is generated **once** and replayed for every strategy, so the only thing that differs between runs is the controller.

| Strategy | Mean wait | P95 wait | Worst-stop wait | Headway CV | Left behind / run |
|---|---|---|---|---|---|
| A · Fixed schedule | 132.9 s | 316.5 s | 162.0 s | 0.446 | 103.4 |
| B · Headway control | 131.5 s | 319.4 s | 159.5 s | 0.434 | 109.3 |
| **C · FlowSync** | **118.9 s** | **261.8 s** | **134.8 s** | **0.304** | **60.1** |
| C vs A | **−10.5%** | **−17.3%** | −16.7% | −31.8% | −41.8% |
| C vs B | −9.6% | −18.0% | −15.5% | −30.0% | −45.0% |

By scenario (mean wait in seconds):

| Scenario | A · Fixed | B · Headway | C · FlowSync | C vs A | C vs B |
|---|---|---|---|---|---|
| normal | 127.8 | 126.3 | 115.5 | −9.6% | −8.5% |
| rush (1.5× demand, 90 min) | 145.2 | 142.3 | 126.7 | −12.8% | −10.9% |
| traffic (1.8× travel time S05→S06, 30 min) | 135.7 | 136.7 | 120.6 | −11.1% | −11.8% |
| surge (2.5× demand at S07, 15 min) | 128.2 | 125.7 | 116.2 | −9.3% | −7.5% |
| gps (BUS003 and BUS007 lose GPS for 10 min) | 127.8 | 126.7 | 115.6 | −9.5% | −8.7% |

- FlowSync had the lowest mean wait of the three strategies in **all 50 of 50** matched worlds. Headway control was worse than the fixed schedule in 21 of 50.
- Paired 95% confidence intervals on every headline difference exclude zero (see `results/summary_metrics.csv`).
- In the GPS-outage scenario FlowSync's mean wait was effectively unchanged (115.6 s vs 115.5 s in the normal scenario), because affected buses fall back safely instead of being controlled on bad data.

### Trade-offs

Holding is not free, and we report what it costs:

- FlowSync holds buses about **38.5 times per 4-hour run** (headway control: 10.4). Riders already on board absorb about **47,000 passenger-seconds** of holding delay per run, compared with about 82,000 passenger-seconds of waiting saved.
- As a result, **total door-to-door journey time improves by only about 1.2%**. The main benefits are **reliability and fairness**: shorter worst-case waits, more even service across stops, and far fewer passengers left behind. FlowSync does not make trips dramatically faster.
- Vehicle-km is unchanged (same fleet, same route). **No fuel or emissions savings are claimed.**

The full method, findings and limitations are in [`results/evaluation_report.md`](results/evaluation_report.md). The charts are in [`results/charts/`](results/charts/).

![Average passenger waiting time by scenario](results/charts/mean_wait.png)

The dashboard's Results tab shows the same benchmark interactively:

![Results tab of the dashboard](docs/results_tab.png)

---

## Architecture

```mermaid
flowchart LR
    EV["Seeded external events<br/>(passengers, traffic, GPS outages)"] --> SIM["Simulator<br/>(ground truth)"]
    SIM --> TEL["Telemetry adapter<br/>stale after 30 s"]
    TEL --> OBS["Observed state"]
    OBS --> FC["Forecasting<br/>demand EWMA, travel times, ETAs"]
    FC --> CTRL["Controller<br/>A fixed · B headway · C FlowSync"]
    OBS --> CTRL
    CTRL --> GATE["Safety gate +<br/>dispatcher approval"]
    GATE -->|revalidated hold| SIM
    SIM --> MET["Metrics<br/>(evaluation only)"]
    SIM --> API["FastAPI"] --> UI["React dashboard"]
```

The controller **never reads simulation truth or future events**. It sees only the delayed, sometimes-missing telemetry a real dispatcher would have. Test T10 enforces this.

| Module | Responsibility |
|---|---|
| `backend/config.py` | Load and validate the route, demand and run configuration |
| `backend/events.py` | Pre-generate immutable, seeded worlds (independent RNG streams) |
| `backend/simulator.py` | 5-second tick simulation: FIFO boarding, capacity, dwell `10 + 2B + 1.5A`, terminal slots |
| `backend/telemetry.py` | The only bridge from truth to the controller; GPS drops, staleness, observed stop departures |
| `backend/forecasting.py` | Demand forecast (0.7 EWMA + 0.3 profile), learned segment speeds, ETAs, headway gaps |
| `backend/optimizer.py` | FlowSync's 15-minute look-ahead and cost function |
| `backend/controllers.py` | Strategies A/B/C, confidence fallback, safety checks, recommendation lifecycle |
| `backend/metrics.py` | Cohort metrics: censored waits, P95, worst stop, left behind, headway CV, holding delay |
| `backend/experiments.py` | Matched benchmark CLI and report generation |
| `backend/service.py`, `backend/main.py` | Single-owner live simulation behind a FastAPI API |
| `frontend/` | React + Recharts dashboard: Simulation, Passenger and Results tabs |

---

## Quick start

Requirements: **Python 3.11+** (tested on 3.13 and 3.14) and **Node.js 20.19+** (tested on 22 and 24).

```bash
git clone https://github.com/swapnilrob/FlowSync.git
cd FlowSync
python -m venv .venv
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# macOS / Linux:         source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m pytest backend/tests -q          # 45 tests should pass
```

### Run the dashboard

Use two terminals, both started from the repository root.

```bash
# Terminal 1: API (http://localhost:8000/docs)
uvicorn backend.main:app --port 8000

# Terminal 2: dashboard (http://localhost:5173)
cd frontend
npm install        # first time only
npm run dev
```

If the API runs somewhere else, copy `frontend/.env.example` to `frontend/.env` and set `VITE_API_BASE_URL`.

### Reproduce the benchmark

```bash
python -m backend.experiments --seeds 101-110 --scenarios all --out results
python tools/plot_results.py results
```

150 runs take about 30 seconds on an ordinary laptop. Runs are fully deterministic: the same seed and code give identical numbers on any machine. **Seeds 1–5 are development seeds** (used for tuning). Reported results use only the held-out seeds 101–110.

---

## Dashboard tour

| Tab | What it shows |
|---|---|
| **Simulation** | Schematic route map with live buses (occupancy ring, amber ring when holding, grey "?" when GPS is stale); stop queues; recommendation cards with reason, confidence and expiry; Approve / Reject; a "Why?" log explaining every decision, including when FlowSync chose *not* to hold; live disruption buttons |
| **Passenger** | Next two buses for a stop, crowding level, and a clear notice when a time is an estimate rather than live tracking |
| **Results** | The saved 150-run benchmark: comparison table, four charts (including the holding-delay trade-off) and a CSV download |

**Suggested demo:**
1. Reset with seed 42, scenario `rush`, mode `A · Fixed`, and start at 200×. Buses bunch.
2. Switch live to `C · FlowSync`. The simulation pauses on the first recommendation; read the reason and approve it.
3. Trigger a GPS outage. Affected buses turn grey and FlowSync logs a local fallback.
4. Open Results for the fair, matched comparison.

> A live mode switch or an injected disruption is a **demonstration**, not a benchmark. Such runs are flagged `live_modified`. Scientific claims come only from the matched runs.

---

## API

All endpoints are under `/api`. Interactive documentation is at `http://localhost:8000/docs`.

| Method & path | Purpose |
|---|---|
| `GET /health` | Liveness check |
| `GET /routes` | Stops, segments and data provenance |
| `POST /simulation/reset` | New run (seed, scenario, mode, approval mode) |
| `POST /simulation/start` · `/pause` · `/step` | Clock control (speeds 1–200×) |
| `POST /simulation/mode` · `/scenario` · `/approval_mode` | Live demo switches |
| `POST /simulation/disruption` | Inject a traffic jam or GPS outage (demo only) |
| `GET /simulation/state` | Observed buses and stops, labelled truth metrics, pending recommendations, decision log |
| `GET /recommendations` · `POST /recommendations/{id}/approve` · `/reject` | Dispatcher workflow. Returns `409` if stale, expired or already decided |
| `GET /passenger/eta?stop_id=S04` | Next arrivals, crowding and staleness notice |
| `GET /results` · `GET /results/raw.csv` | Saved benchmark |
| `POST /experiments/run` · `GET /experiments/{job_id}` | Small background benchmark on fresh, independent instances |

---

## Testing

`python -m pytest backend/tests -q` runs 45 tests:

| ID | What is verified |
|---|---|
| T01 | Invalid route, demand or config files are rejected with readable errors |
| T02 | Passenger conservation: everyone is waiting, on board or completed, never in two places |
| T03 | Capacity is never exceeded; boarding is first-in, first-out |
| T04 | No skipped stops; valid durations |
| T05 / T06 | Same seed gives an identical world and results; all three strategies share the same event hash |
| T07 | Holds only at control points, ≤ 90 s per visit, never on a moving bus or a stale visit |
| T08 | Approve once (idempotent); rejected or expired recommendations never apply |
| T09 | GPS outage marks buses stale; no holds on stale buses; low data quality falls back |
| T10 | Controller modules cannot import or receive simulation truth |
| T13 | Metrics match a hand-calculated fixture, including censored waits |
| T14 | Benchmark writes three strategy rows per world with no placeholder values |
| API | Status codes (404 / 409 / 422), GET never advances time, approval over HTTP, auto-pause for approval |

---

## Repository layout

```
FlowSync/
├── backend/            Python simulation, controllers, API (+ tests/)
├── frontend/           React dashboard (Vite)
├── data/               Synthetic route, demand profile, run configuration
├── results/            Held-out benchmark outputs, report and charts
├── tools/              Data generator, chart plotting, quick dev comparison
├── docs/               Screenshots used in this README
└── AGENTS.md           Rules for coding assistants working on this repo
```

---

## Modelling assumptions and limitations

- **Synthetic data.** The corridor geometry, travel times (240–360 s per segment) and demand (1–3 passengers/min/stop with a morning-peak shape) are modelled, not calibrated against field data.
- **Fleet and timetable.** 20 buses with capacity 50, target headway H = 210 s, and 240 s of timetable recovery at the terminal.
- **Passenger model.** Trips are 1–5 stops long, chosen uniformly. The look-ahead assumes one third of riders alight at each stop.
- **Simplifications.** Passengers arriving during a dwell wait for the next bus; nobody boards during a hold; overtaking is allowed.
- **One control action.** Holding is the only action: no stop-skipping, short-turning or fleet changes. Benefits depend on crews following approved holds.
- **Tuning.** FlowSync's minimum-improvement threshold (0.001, versus an initial design value of 0.01) was tuned on development seeds 1–5 only.
- **Privacy.** Only counts and vehicle positions are used. No passenger identities, accounts or payments are involved.

---

## Team

- Swapnil Rob
- Afiah Tabassum Mou
- Akil Hossain
- Abdullah Khondoker
- Saber Sadik

Built for the WFEO Hackathon 2027 (Sustainable Transport Engineering).

## License

No license has been chosen yet. Until one is added, all rights are reserved by the authors.
