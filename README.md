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

## Status
- [x] Step 1: data files, validation, seeded external events (T01, T05, T06)
- [x] Step 2: simulator core (T02–T05, hold validation)
- [x] Step 3: telemetry, forecasting, controllers (T07–T10)
- [ ] Step 4: metrics and benchmark CLI
- [ ] Step 5: FastAPI
- [ ] Step 6: React dashboard
