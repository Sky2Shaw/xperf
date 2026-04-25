"""Shared enums and small types used across models."""
from enum import StrEnum

from pydantic import BaseModel, Field


# Reserved parent_patch_id used when a family/patch sits directly on top of
# the project's baseline commit (no prior accepted patch). Centralized here
# so migration scripts, init_search_tree, summarize, and judge prompts agree.
BASELINE_PARENT = "baseline"


class Direction(StrEnum):
    SCALAR = "scalar"
    TRANSFER = "transfer"
    PIPELINE = "pipeline"
    TILING = "tiling"
    LAYOUT = "layout"
    FUSION = "fusion"
    PARALLEL = "parallel"


class PatchStatus(StrEnum):
    PROPOSED = "proposed"
    VALIDATED_LOCAL = "validated_local"
    ACCEPTED_PARTIAL_STATIC = "accepted_partial_static"
    ACCEPTED_PARTIAL_PROFILED = "accepted_partial_profiled"
    PROMOTED_TO_STACK = "promoted_to_stack"
    ACCEPTED_FINAL = "accepted_final"
    REJECTED = "rejected"


class TaskType(StrEnum):
    DIAGNOSE = "diagnose"
    PLAN = "plan"
    REWRITE = "rewrite"
    EVAL_PROFILE = "eval_profile"
    JUDGE = "judge"
    STACK = "stack"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SourceLocation(BaseModel):
    file: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
