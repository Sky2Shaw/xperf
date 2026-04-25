"""Task packets — one per subagent invocation."""
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

from .common import Direction, SourceLocation, TaskType


class TaskPacketBase(BaseModel):
    task_id: str
    type: TaskType
    enabled_directions: list[Direction]


class DiagnoseTask(TaskPacketBase):
    type: Literal[TaskType.DIAGNOSE] = TaskType.DIAGNOSE
    source_roots: list[str]
    entry_files: list[str]
    benchmark_case: str
    output_file: str


class PlanInputs(BaseModel):
    diagnosis: str
    profile_summary: str | None = None
    family_registry: str
    summary: str


class PlanBudgets(BaseModel):
    max_families: int = 2
    max_patch_specs_per_family: int = 2


class PlanTask(TaskPacketBase):
    type: Literal[TaskType.PLAN] = TaskType.PLAN
    inputs: PlanInputs
    budgets: PlanBudgets
    output_plan: str


class RewriteOutputs(BaseModel):
    patch_diff: str
    patch_meta: str
    rewrite_summary: str


class RewriteTask(TaskPacketBase):
    type: Literal[TaskType.REWRITE] = TaskType.REWRITE
    patch_id: str
    direction: Direction
    family_id: str
    action: str
    target_region: str
    target_metric: str
    worktree: str
    source_locations: list[SourceLocation]
    constraints: list[str]
    outputs: RewriteOutputs


class EvalOutputs(BaseModel):
    eval_result: str


class EvalTask(TaskPacketBase):
    type: Literal[TaskType.EVAL_PROFILE] = TaskType.EVAL_PROFILE
    patch_id: str
    direction: Direction
    worktree: str
    benchmark_case: str
    guard_cases: list[str] = Field(default_factory=list)
    run_compile: bool = True
    run_correctness: bool = True
    run_perf: bool = True
    run_static_reanalysis: bool = False
    run_profile: bool = False
    profile_mode: Literal["direction_focus", "broad"] | None = None
    profile_direction: Direction | None = None
    compare_to: str | None = None
    outputs: EvalOutputs


class JudgeTask(TaskPacketBase):
    type: Literal[TaskType.JUDGE] = TaskType.JUDGE
    patch_id: str
    eval_result: str
    profile_summary: str | None = None
    patch_meta: str
    output_judgment: str


TaskPacket = Annotated[
    DiagnoseTask | PlanTask | RewriteTask | EvalTask | JudgeTask,
    Field(discriminator="type"),
]

_adapter: TypeAdapter[TaskPacket] = TypeAdapter(TaskPacket)


def load_task_packet(data: dict[str, Any]) -> TaskPacket:
    return _adapter.validate_python(data)
