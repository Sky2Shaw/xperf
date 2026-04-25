"""Judgment produced by judge-stack subagent."""
from pydantic import BaseModel

from .common import PatchStatus


class FamilyUpdate(BaseModel):
    family_id: str
    parent_patch_id: str
    belief_score_delta: float
    next_policy: str


class Judgment(BaseModel):
    patch_id: str
    status: PatchStatus
    reasoning: dict[str, bool]
    family_update: FamilyUpdate
    recommendations: list[str]
