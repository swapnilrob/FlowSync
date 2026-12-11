"""Generate the synthetic FlowSync route and demand files in data/.

Run from repo root:  python tools/make_data.py
All values are SYNTHETIC. Stop names are a schematic inspired by the
Mirpur-Banani circular corridor; positions are NOT real coordinates.
"""
import csv
import json
import math
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"

NAMES = [
    "Mirpur 10", "Mirpur 14", "Kochukhet", "Kafrul", "Banani DOHS",
    "Banani Rd 11", "Chairman Bari", "Mohakhali", "Jahangir Gate",
    "Agargaon", "Taltola", "Mirpur 2",
]
# travel seconds per segment (240-360 s per SRS) and km
TRAVEL_S = [300, 270, 330, 300, 240, 285, 360, 315, 270, 300, 255, 315]
DIST_KM = [1.0, 0.9, 1.2, 1.0, 0.8, 0.95, 1.3, 1.1, 0.9, 1.0, 0.85, 1.1]
# base arrivals/min per stop (1-3 per SRS); busier hubs higher
BASE_RATE = [2.6, 1.4, 1.6, 1.2, 1.5, 2.2, 2.0, 2.8, 1.8, 2.4, 1.3, 1.9]


def main() -> None:
    DATA.mkdir(exist_ok=True)
    stops = []
    for i, name in enumerate(NAMES):
        ang = 2 * math.pi * i / len(NAMES) - math.pi / 2
        stops.append({
            "stop_id": f"S{i + 1:02d}",
            "name": f"{name} (modeled)",
            "order": i,
            "x": round(0.5 + 0.42 * math.cos(ang), 3),
            "y": round(0.5 + 0.38 * math.sin(ang), 3),
            "control_point": i in (0, 3, 7),  # S01 terminal, S04, S08
        })
    segments = []
    for i in range(len(NAMES)):
        segments.append({
            "from_stop": f"S{i + 1:02d}",
            "to_stop": f"S{(i + 1) % len(NAMES) + 1:02d}",
            "distance_km": DIST_KM[i],
            "travel_s": TRAVEL_S[i],
        })
    (DATA / "stops.json").write_text(json.dumps(
        {"provenance": "synthetic", "terminal_stop_id": "S01", "stops": stops}, indent=2))
    (DATA / "segments.json").write_text(json.dumps(
        {"provenance": "synthetic", "segments": segments}, indent=2))

    # 15-minute buckets covering warm-up (30 min) + measurement (240 min)
    with open(DATA / "demand_profiles.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["stop_id", "minute_start", "arrivals_per_minute"])
        for i in range(len(NAMES)):
            for b in range(18):
                m = b * 15
                # gentle morning-peak shape: rises to 1.2x near minute 120
                shape = 0.85 + 0.35 * math.exp(-((m - 120) / 70) ** 2)
                w.writerow([f"S{i + 1:02d}", m, round(BASE_RATE[i] * shape, 3)])
    print("wrote", [p.name for p in DATA.iterdir()])


if __name__ == "__main__":
    main()
