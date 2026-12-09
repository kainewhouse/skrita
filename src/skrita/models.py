"""The storage contract between decoders and all downstream calculations.

SI units, aware UTC timestamps, null for unknown values. Samples retain file order;
we never sort a broken recording into an apparently valid personal record.
"""

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = 1


def utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError("Timestamps must include a timezone")
    return value.astimezone(UTC)


class Model(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")


class Sample(Model):
    time: datetime | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    altitude_m: float | None = None
    distance_m: float | None = Field(default=None, ge=0)
    speed_mps: float | None = Field(default=None, ge=0)
    heart_rate_bpm: float | None = Field(default=None, ge=0, le=300)
    power_w: float | None = Field(default=None, ge=0)
    cadence_rpm: float | None = Field(default=None, ge=0)
    temperature_c: float | None = None
    # A new track segment is a hard continuity boundary, even if timestamps are close.
    part: int = 0

    _utc_time = field_validator("time")(utc)


class Lap(Model):
    start: datetime | None = None
    end: datetime | None = None
    elapsed_s: float | None = Field(default=None, ge=0)
    timer_s: float | None = Field(default=None, ge=0)
    distance_m: float | None = Field(default=None, ge=0)

    _utc_times = field_validator("start", "end")(utc)


class TimerInterval(Model):
    start: datetime
    end: datetime

    _utc_times = field_validator("start", "end")(utc)


class Activity(Model):
    schema_version: int = SCHEMA_VERSION
    session_index: int = 0
    name: str
    sport: str = "other"
    sub_sport: str | None = None
    source_format: str
    parser_version: str
    start: datetime | None = None
    end: datetime | None = None
    samples: list[Sample] = Field(default_factory=list)
    laps: list[Lap] = Field(default_factory=list)
    timer_intervals: list[TimerInterval] = Field(default_factory=list)
    source_summary: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)

    _utc_times = field_validator("start", "end")(utc)


class Metric(Model):
    value: float | None
    unit: str
    method: str
    coverage: float | None = Field(default=None, ge=0, le=1)
    details: dict[str, Any] = Field(default_factory=dict)


class BestEffort(Model):
    kind: str  # distance or power
    target: float  # metres or seconds respectively
    value: float  # elapsed seconds or watts respectively
    start: datetime
    end: datetime
    method: str
    eligible: bool = True

    _utc_times = field_validator("start", "end")(utc)


class DistanceSplit(Model):
    ordinal: int
    block: int
    start_distance_m: float
    end_distance_m: float
    distance_m: float
    elapsed_s: float
    moving_time_s: float
    moving_pace_s_per_km: float | None
    gap_pace_s_per_km: float | None
    gap_coverage: float | None
    elevation_change_m: float | None
    average_heart_rate_bpm: float | None
    heart_rate_coverage: float
    average_cadence_rpm: float | None
    cadence_coverage: float
    partial: bool


class Analysis(Model):
    version: str
    metrics: dict[str, Metric]
    efforts: list[BestEffort]
    warnings: list[str]
    splits: dict[str, list[DistanceSplit]] = Field(default_factory=dict)


def canonical_sport(value: str | None, sub_sport: str | None = None) -> str:
    text = (value or "other").lower().replace(" ", "_")
    sub = (sub_sport or "").lower()
    if "e_bik" in sub or "e-bik" in text or "ebik" in text:
        return "e_cycling"
    text = {
        "biking": "cycling",
        "bike": "cycling",
        "run": "running",
        "walk": "walking",
        "hike": "hiking",
    }.get(text, text)
    if sub in {"indoor_cycling", "treadmill", "indoor_running", "virtual_activity"}:
        return "indoor_" + text
    return text
