# FlowSync — WFEO Hackathon 2027, Challenge 3

Simulation-first prototype of adaptive bus coordination for a schematic
Dhaka circular corridor (Mirpur–Banani, **synthetic data**). See `SRS.md`.

## Setup
```bash
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1     macOS/Linux: source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m pytest backend/tests -q
```

## Data
`python tools/make_data.py` regenerates `data/stops.json`, `segments.json`
and `demand_profiles.csv`. `data/config.json` holds run settings and scenario windows.

## Benchmark (150 matched runs, held-out seeds 101–110)
```bash
python -m backend.experiments --seeds 101-110 --scenarios all --out results
python tools/plot_results.py results
```
Read `results/evaluation_report.md`. Seeds 1–5 are for tuning only.

## Run the demo (two terminals, from the repo root)
```powershell
# terminal 1 (backend)
.venv\Scripts\Activate.ps1
uvicorn backend.main:app --port 8000
# terminal 2 (frontend, first time: npm install)
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. API docs: http://localhost:8000/docs.

## Status
- [x] Step 1: data files, validation, seeded external events (T01, T05, T06)
- [x] Step 2: simulator core (T02–T05, hold validation)
- [x] Step 3: telemetry, forecasting, controllers (T07–T10)
- [x] Step 4: metrics and benchmark CLI (T13, T14); held-out results in `results/`
- [x] Step 5: FastAPI (`uvicorn backend.main:app --port 8000`, docs at http://localhost:8000/docs)
- [x] Step 6: React dashboard
