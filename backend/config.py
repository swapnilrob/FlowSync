"""Load and validate route, demand and run configuration (SRS section 4).

Everything here is pure data: no simulation logic. Invalid files raise
DataValidationError with a readable message (test T01).
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

Mode = Literal["fixed", "headway", "flowsync"]
Scenario = Literal["normal", "rush", "traffic", "surge", "gps"]
SCENARIOS: tuple[str, ...] = ("normal", "rush", "traffic", "surge", "gps")
MODES: tuple[str, ...] = ("fixed", "headway", "flowsync")


class DataValidationError(ValueError):
    pass


class Stop(BaseModel):
    stop_id: str
    name: str
    order: int = Field(ge=0)
    x: float
    y: float
    control_point: bool = False
    lat: float | None = None
    lon: float | None = None

    @model_validator(mode="after")
    def _latlon_together(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError(f"{self.stop_id}: lat and lon must be given together")
        return self


class Segment(BaseModel):
    from_stop: str
    to_stop: str
    distance_km: float = Field(gt=0)
    travel_s: float = Field(gt=0)


class RunConfig(BaseModel):
    fleet_size: int = Field(ge=2, le=60)
    capacity: int = Field(ge=1, le=200)
    step_s: int = Field(gt=0)
    warmup_s: int = Field(ge=0)
    measure_s: int = Field(gt=0)
    drain_s: int = Field(ge=0)
    control_interval_s: int = Field(gt=0)
    horizon_s: int = Field(gt=0)
    max_hold_s: int = Field(ge=0, le=300)
    seed: int = 42
    scenario: Scenario = "rush"
    mode: Mode = "fixed"
    approval_mode: Literal["manual", "auto"] = "manual"
    dwell_base_s: float = 10
    board_s: float = 2.0
    alight_s: float = 1.5
    terminal_turnaround_s: int = 20
    nominal_dwell_s: float = 30
    schedule_recovery_s: int = 240     # timetable slack at terminal
    scenario_windows: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def _divisible(self):
        for k in ("warmup_s", "measure_s", "drain_s", "control_interval_s", "horizon_s"):
            if getattr(self, k) % self.step_s:
                raise ValueError(f"{k} must be divisible by step_s={self.step_s}")
        return self

    @property
    def measure_start_s(self) -> int:
        return self.warmup_s

    @property
    def measure_end_s(self) -> int:
        return self.warmup_s + self.measure_s

    @property
    def end_s(self) -> int:
        return self.warmup_s + self.measure_s + self.drain_s


@dataclass
class Route:
    stops: list[Stop]
    segments: list[Segment]
    terminal_stop_id: str
    provenance: str
    # demand[stop_index] = list of (minute_start, rate) sorted by minute
    demand: list[list[tuple[int, float]]] = field(default_factory=list)

    @property
    def n_stops(self) -> int:
        return len(self.stops)

    @property
    def stop_ids(self) -> list[str]:
        return [s.stop_id for s in self.stops]

    def index_of(self, stop_id: str) -> int:
        return self.stop_ids.index(stop_id)

    def base_rate(self, stop_idx: int, t_s: float) -> float:
        """Historical profile rate (passengers/min) for a stop at sim time t."""
        minute = t_s / 60.0
        rate = self.demand[stop_idx][0][1]
        for m, r in self.demand[stop_idx]:
            if m <= minute:
                rate = r
            else:
                break
        return rate

    @property
    def nominal_travel_s(self) -> float:
        return sum(s.travel_s for s in self.segments)


def nominal_round_trip_s(route: Route, cfg: RunConfig) -> float:
    return (route.nominal_travel_s + route.n_stops * cfg.nominal_dwell_s
            + cfg.terminal_turnaround_s + cfg.schedule_recovery_s)


def target_headway_s(route: Route, cfg: RunConfig) -> int:
    """H = nominal round trip / fleet, rounded to a step (SRS 4)."""
    h = nominal_round_trip_s(route, cfg) / cfg.fleet_size
    return int(round(h / cfg.step_s) * cfg.step_s)


# ---------------------------------------------------------------- loaders
def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError as e:
        raise DataValidationError(f"missing data file: {path.name}") from e
    except json.JSONDecodeError as e:
        raise DataValidationError(f"{path.name} is not valid JSON: {e}") from e


def validate_route(stops_raw: dict, segments_raw: dict, demand_rows: list[dict]) -> Route:
    try:
        stops = [Stop(**s) for s in stops_raw["stops"]]
        segments = [Segment(**s) for s in segments_raw["segments"]]
    except (KeyError, TypeError, ValidationError) as e:
        raise DataValidationError(f"route schema error: {e}") from e

    stops.sort(key=lambda s: s.order)
    ids = [s.stop_id for s in stops]
    if len(set(ids)) != len(ids):
        raise DataValidationError("duplicate stop_id")
    if [s.order for s in stops] != list(range(len(stops))):
        raise DataValidationError("stop orders must be contiguous from 0")
    if len(stops) < 3:
        raise DataValidationError("need at least 3 stops")
    terminal = stops_raw.get("terminal_stop_id", ids[0])
    if terminal != ids[0]:
        raise DataValidationError("terminal must be the stop with order 0")
    if not stops[0].control_point:
        raise DataValidationError("terminal must be a control point")

    # exactly one segment from each stop to the next, last wraps to first
    by_from = {}
    for seg in segments:
        if seg.from_stop in by_from:
            raise DataValidationError(f"duplicate segment from {seg.from_stop}")
        by_from[seg.from_stop] = seg
    ordered = []
    for i, sid in enumerate(ids):
        nxt = ids[(i + 1) % len(ids)]
        seg = by_from.get(sid)
        if seg is None or seg.to_stop != nxt:
            raise DataValidationError(f"broken loop: expected segment {sid}->{nxt}")
        ordered.append(seg)
    if len(segments) != len(ids):
        raise DataValidationError("extra segments not on the loop")

    demand: list[list[tuple[int, float]]] = [[] for _ in ids]
    for row in demand_rows:
        try:
            idx = ids.index(row["stop_id"])
            m, r = int(row["minute_start"]), float(row["arrivals_per_minute"])
        except (ValueError, KeyError) as e:
            raise DataValidationError(f"bad demand row {row}: {e}") from e
        if r < 0:
            raise DataValidationError(f"negative demand rate in {row}")
        demand[idx].append((m, r))
    for i, d in enumerate(demand):
        if not d:
            raise DataValidationError(f"no demand profile for {ids[i]}")
        d.sort()
        if d[0][0] != 0:
            raise DataValidationError(f"demand for {ids[i]} must start at minute 0")

    return Route(stops=stops, segments=ordered, terminal_stop_id=terminal,
                 provenance=stops_raw.get("provenance", "synthetic"), demand=demand)


def load_route(data_dir: Path = DATA_DIR) -> Route:
    stops_raw = _read_json(data_dir / "stops.json")
    segments_raw = _read_json(data_dir / "segments.json")
    try:
        with open(data_dir / "demand_profiles.csv", newline="") as f:
            rows = list(csv.DictReader(f))
    except FileNotFoundError as e:
        raise DataValidationError("missing data file: demand_profiles.csv") from e
    return validate_route(stops_raw, segments_raw, rows)


def load_config(data_dir: Path = DATA_DIR, **overrides) -> RunConfig:
    raw = _read_json(data_dir / "config.json")
    raw.update(overrides)
    try:
        return RunConfig(**raw)
    except ValidationError as e:
        raise DataValidationError(f"config error: {e}") from e
