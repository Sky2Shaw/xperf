"""Per (family_id, parent_patch_id) stagnation counters."""
from pydantic import BaseModel, RootModel


class StagnationEntry(BaseModel):
    rewrite_fail_streak: int = 0
    perf_no_best_streak: int = 0
    best_J_so_far: float = 0.0
    last_round: int = 0


class StagnationStore(RootModel[dict[str, StagnationEntry]]):
    """Key format: f"{family_id}::{parent_patch_id}"."""
    pass
