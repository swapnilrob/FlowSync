"""API request schemas (SRS 9). Pydantic rejects bad enums/ranges with 422."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Mode = Literal["fixed", "headway", "flowsync"]
Scenario = Literal["normal", "rush", "traffic", "surge", "gps"]
SPEEDS = (1, 5, 10, 50, 100, 200)


class ResetRequest(BaseModel):
    seed: int = Field(42, ge=0, le=10**9)
    scenario: Scenario = "rush"
    mode: Mode = "fixed"
    approval_mode: Literal["manual", "auto"] = "manual"
    pause_on_recommendation: bool = True


class StartRequest(BaseModel):
    speed: int = 50

    @field_validator("speed")
    @classmethod
    def _speed(cls, v: int) -> int:
        if v not in SPEEDS:
            raise ValueError(f"speed must be one of {SPEEDS}")
        return v


class StepRequest(BaseModel):
    ticks: int = Field(1, ge=1, le=5000)


class ModeRequest(BaseModel):
    mode: Mode


class ScenarioRequest(BaseModel):
    scenario: Scenario


class ApprovalModeRequest(BaseModel):
    approval_mode: Literal["manual", "auto"]


class DisruptionRequest(BaseModel):
    kind: Literal["traffic", "gps"]
    duration_s: int = Field(600, ge=60, le=3600)
    segment_from: str = "S05"                    # traffic: slowed segment start stop
    multiplier: float = Field(1.8, ge=1.0, le=4.0)
    bus_ids: list[str] = Field(default_factory=lambda: ["BUS003", "BUS007"])


class ExperimentRequest(BaseModel):
    scenarios: list[Scenario] = Field(default_factory=lambda: ["normal", "rush"])
    seeds: list[int] = Field(default_factory=lambda: [101, 102, 103], min_length=1, max_length=10)
