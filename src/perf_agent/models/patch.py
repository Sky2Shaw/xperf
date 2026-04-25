"""Patch metadata and rewrite summary."""
from typing import Literal

from pydantic import BaseModel

from .common import Direction, RiskLevel


class PatchMeta(BaseModel):
    patch_id: str
    parent_patch_id: str
    direction: Direction
    family_id: str
    action: str
    target_region: str
    target_metric: str
    files_touched: list[str]
    touch_fingerprint: list[str]
    dependencies: list[str]
    conflicts_with: list[str]
    composability: RiskLevel
    risk: RiskLevel


class RewriteSummary(BaseModel):
    patch_id: str
    status: Literal["applied", "failed_safely"]
    reason: str
    files_touched: list[str]
    diff_lines_added: int
    diff_lines_removed: int
