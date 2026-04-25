"""Eval result produced by eval-profile subagent."""
from typing import Literal

from pydantic import BaseModel

from .common import Direction

CaseResult = Literal["pass", "fail", "skipped"]


class CorrectnessResult(BaseModel):
    primary_case: CaseResult
    guard_cases: dict[str, CaseResult]


class PerformanceResult(BaseModel):
    baseline_us: float
    candidate_us: float
    delta_pct: float
    repeat: int
    warmup: int
    metric: str
    noise_level_pct: float


class TargetMetricResult(BaseModel):
    name: str
    static_delta_pct: float | Literal["not_analyzed"]
    profile_delta_pct: float | Literal["not_profiled"]


class EvalResult(BaseModel):
    patch_id: str
    direction: Direction
    compile: Literal["pass", "fail", "skipped"]
    correctness: CorrectnessResult
    performance: PerformanceResult
    target_metric: TargetMetricResult
    side_effects: dict[str, str]
    logs: dict[str, str]
