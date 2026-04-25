"""Profile summary produced by eval-profile subagent."""
from typing import Literal

from pydantic import BaseModel

from .common import Direction


class TargetMetricDiff(BaseModel):
    metric: str
    baseline: float
    candidate: float
    delta_pct: float


class Confidence(BaseModel):
    level: Literal["low", "medium", "high"]
    sample_count: int
    noise_level_pct: float
    is_statistically_significant: bool


class Verdict(BaseModel):
    target_metric_improved: bool
    target_hotspot_hit: bool
    bottleneck_shift: str


class ProfileSummary(BaseModel):
    profile_id: str
    patch_id: str
    direction: Direction
    path_cost_model: dict[str, int | float | Literal["unknown"]]
    target_metric_diff: TargetMetricDiff
    confidence: Confidence
    verdict: Verdict
    raw_log_path: str | None = None
    parser_status: Literal["ok", "not_implemented"] = "ok"
