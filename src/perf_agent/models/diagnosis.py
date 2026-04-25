"""Diagnosis output produced by the diagnose subagent."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .common import Direction, SourceLocation


class Region(BaseModel):
    name: str
    score: float = Field(ge=0.0, le=1.0)
    metrics: dict[str, int | float]
    source_locations: list[SourceLocation]
    candidate_actions: list[str]


class DirectionDiagnosis(BaseModel):
    bottleneck_type: str
    score: float = Field(ge=0.0, le=1.0)
    metrics: dict[str, int | float]
    regions: list[Region]


DirectionScore = float | Literal["not_enabled"]


class Diagnosis(BaseModel):
    diagnosis_id: str
    enabled_directions: list[Direction]
    dominant_direction: Direction | Literal["unknown"]
    direction_scores: dict[str, DirectionScore]
    directions: dict[Direction, DirectionDiagnosis]

    @model_validator(mode="after")
    def _disabled_direction_must_not_appear_in_directions(self) -> "Diagnosis":
        enabled = set(self.enabled_directions)
        for d in self.directions:
            if d not in enabled:
                raise ValueError(f"direction {d!r} appears in directions but is not enabled")
        return self
