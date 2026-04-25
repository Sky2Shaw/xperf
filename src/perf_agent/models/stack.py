"""Patch stack specification."""
from typing import Literal

from pydantic import BaseModel, model_validator

from .common import Direction


class StackSpec(BaseModel):
    stack_id: str
    base_commit: str
    patches: list[str]
    directions: list[Direction]
    composition_type: Literal["same_direction", "cross_direction"]
    apply_order: list[str]
    selection_reason: list[str]
    risk: list[str]
    status: Literal["pending_apply", "applied", "evaluated", "accepted", "rejected"]
    parent_links: dict[str, str] = {}

    @model_validator(mode="after")
    def _consistent(self) -> "StackSpec":
        if sorted(self.apply_order) != sorted(self.patches):
            raise ValueError("apply_order must be a permutation of patches")
        expected = "same_direction" if len(set(self.directions)) == 1 else "cross_direction"
        if self.composition_type != expected:
            raise ValueError(f"composition_type {self.composition_type!r} inconsistent with directions {self.directions}")
        return self
