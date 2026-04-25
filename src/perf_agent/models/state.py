"""Persistent state files (state/*.json)."""
from typing import Literal

from pydantic import BaseModel, RootModel

from .common import Direction, PatchStatus

Phase = Literal[
    "baseline_diagnosis", "planning", "rewriting", "stacking", "reporting",
]


class Budgets(BaseModel):
    max_patches_per_epoch: int
    max_profile_runs_per_epoch: int
    max_stack_trials_per_epoch: int
    max_failed_rewrites_per_family: int
    stagnation_K_rewrite: int = 3
    stagnation_K_perf: int = 5


class RunState(BaseModel):
    task_id: str
    phase: Phase
    epoch_id: int
    baseline_commit: str
    enabled_directions: list[Direction]
    current_direction: Direction | Literal["unknown"]
    next_tasks: list[str]
    budgets: Budgets


class FamilyRecord(BaseModel):
    family_id: str
    direction: Direction
    target_bottleneck: str
    target_region: str
    status: Literal["promising", "exhausted", "failed", "accepted"]
    belief_by_parent: dict[str, float]   # parent_patch_id -> score, clamp [-1, 1]
    attempts: int
    accepted_partial_static: int
    accepted_partial_profiled: int
    accepted_final: int
    recent_failure_modes: list[str]
    next_policy: str


class FamilyRegistry(RootModel[dict[str, FamilyRecord]]):
    pass


class PatchRecord(BaseModel):
    patch_id: str
    parent_patch_id: str
    direction: Direction
    family_id: str
    status: PatchStatus
    base_commit: str
    target_region: str
    action: str
    target_metric: str
    touch_fingerprint: list[str]
    dependencies: list[str]
    conflicts_with: list[str]
    composability: Literal["low", "medium", "high", "unknown"]
    metrics: dict[str, float | int]
    side_effects: dict[str, str]
    artifacts: dict[str, str]


class PatchRegistry(RootModel[dict[str, PatchRecord]]):
    pass


class StackRecord(BaseModel):
    stack_id: str
    patches: list[str]
    base_commit: str
    status: Literal["pending_apply", "applied", "evaluated", "accepted", "rejected"]
    artifacts: dict[str, str] = {}


class StackRegistry(RootModel[dict[str, StackRecord]]):
    pass


class SummaryLatest(BaseModel):
    epoch_id: int
    enabled_directions: list[Direction]
    dominant_direction: Direction | Literal["unknown"]
    dominant_hotspot: str
    best_family: str
    active_partial_patches: list[str]
    recent_failures: list[str]
    next_recommendations: list[str]
