"""Plan and PatchSpec produced by the plan subagent."""
from pydantic import BaseModel, model_validator

from .common import Direction, RiskLevel, SourceLocation


class Family(BaseModel):
    family_id: str
    direction: Direction
    target_bottleneck: str
    target_region: str
    hypothesis: str
    actions: list[str]
    expected_target_metric: str
    risk: RiskLevel
    composability: RiskLevel


class PatchSpec(BaseModel):
    patch_id: str
    parent_patch_id: str
    family_id: str
    direction: Direction
    action: str
    target_region: str
    target_metric: str
    source_locations: list[SourceLocation]
    constraints: list[str]
    expected_effect: dict[str, float]


class Plan(BaseModel):
    plan_id: str
    selected_direction: Direction
    selection_reason: str
    families: list[Family]
    patch_specs: list[PatchSpec]

    @model_validator(mode="after")
    def _patch_specs_consistent(self) -> "Plan":
        family_map = {f.family_id: f for f in self.families}
        for ps in self.patch_specs:
            if ps.family_id not in family_map:
                raise ValueError(f"patch_spec {ps.patch_id}: family_id {ps.family_id!r} not in families")
            family = family_map[ps.family_id]
            if ps.direction != self.selected_direction:
                raise ValueError(f"patch_spec {ps.patch_id}: direction must equal selected_direction")
            if ps.action not in family.actions:
                raise ValueError(f"patch_spec {ps.patch_id}: action {ps.action!r} not in family.actions")
        return self
