# perf-agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build perf-agent — a file-driven Claude Code workflow for direction-aware performance optimization on Ascend kernels. V1 enables only the `scalar` direction. Out of scope: real Ascend toolchain integration (exposed as configurable adapter points).

**Architecture:** Five Claude Code subagents (`diagnose`, `plan`, `rewrite`, `eval-profile`, `judge-stack`) coordinated by a Main Agent through JSON state files and per-task packets. Eight CLI tools (worktree management, patch stack apply, evaluation, profiling, analyzers, summarizer, reporter) live in `src/perf_agent/` as a Python package; `tools/<name>.py` are 3-line shells that preserve spec §11 CLI shape. All inter-agent contracts are pydantic v2 models, validated at every read/write boundary.

**Tech Stack:** Python 3.10+, pydantic v2, typer, jinja2, pyyaml, pytest, ruff, mypy. Git worktrees for patch isolation. No web/daemon/database. No real LLM calls in tests.

**Reference spec:** `docs/superpowers/specs/2026-04-24-perf-agent-design.md`

---

## File Structure (locked at planning time)

Each task produces a self-contained slice. Files are introduced in the task that owns them; later tasks only modify if explicitly noted.

```
src/perf_agent/
  models/{common,task_packet,diagnosis,plan,patch,eval,profile,judgment,stack,state}.py    # Task 2
  directions/loader.py                                                                       # Task 3
  tools/{worktree,patch_stack,evaluate,profile,analyze_perf,analyze_scalar,summarize,report}.py  # Tasks 4-9
  cli/{worktree,patch_stack,evaluate,profile,analyze_perf,analyze_scalar,summarize,report}.py    # Tasks 4-9
tools/<name>.py                       # Tasks 4-9, 3-line shells
directions/scalar/{direction,actions,diagnosis_schema}.json + 3 .md                          # Task 3 + 10
config/{eval,profile}_config.example.yaml                                                    # Tasks 6, 8
templates/report.html.j2                                                                     # Task 9
fixtures/{sample_repo/,mock_eval_config.yaml,sample_*.json,mock_profile_data.json}           # Tasks 6-11
.claude/agents/{diagnose,plan,rewrite,eval-profile,judge-stack}.md                           # Task 10
CLAUDE.md, README.md, pyproject.toml, .gitignore, .ruff.toml                                 # Task 1, 10
state/*.json (initial templates), task_packets/*/example_*.json                              # Task 10
scripts/{init_project,export_schemas}.py                                                     # Tasks 2, 10
tests/test_*.py                                                                              # all tasks
```

**Test-driven order:** Each task writes the failing test first, then minimal implementation to green, then commits. Schema models are written ahead of tools so tools can return typed objects from day one.

---

## Task 1: Project Scaffold

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.ruff.toml`, `README.md`
- Create: `src/perf_agent/__init__.py`
- Create: `tests/__init__.py`, `tests/conftest.py`
- Create: `tests/test_smoke.py`

- [ ] **Step 1: Write `pyproject.toml`**

```toml
[build-system]
requires = ["setuptools>=68", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "perf-agent"
version = "0.1.0"
description = "Direction-aware performance optimization workflow for Ascend kernels"
requires-python = ">=3.10"
dependencies = [
    "pydantic>=2.6",
    "typer>=0.12",
    "jinja2>=3.1",
    "pyyaml>=6.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "pytest-cov>=5.0",
    "ruff>=0.5",
    "mypy>=1.10",
]

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-ra"

[tool.mypy]
files = ["src/perf_agent"]
strict = true

[[tool.mypy.overrides]]
module = "tests.*"
strict = false
```

- [ ] **Step 2: Write `.gitignore`**

```
__pycache__/
*.pyc
.pytest_cache/
.mypy_cache/
.ruff_cache/
*.egg-info/
build/
dist/
.coverage
htmlcov/
worktrees/
artifacts/diagnosis/*
artifacts/profiling_summaries/*
artifacts/patches/*
artifacts/eval_results/*
artifacts/judgments/*
artifacts/stacks/*
artifacts/reports/*
artifacts/logs/*
!artifacts/**/.gitkeep
```

- [ ] **Step 3: Write `.ruff.toml`**

```toml
line-length = 100
target-version = "py310"

[lint]
select = ["E", "F", "I", "B", "UP", "SIM"]
ignore = ["E501"]

[lint.per-file-ignores]
"tests/*" = ["B", "SIM"]
```

- [ ] **Step 4: Write `src/perf_agent/__init__.py`**

```python
"""perf-agent: direction-aware performance optimization workflow."""
__version__ = "0.1.0"
```

- [ ] **Step 5: Write `tests/__init__.py` (empty) and `tests/conftest.py`**

```python
# tests/conftest.py
"""Shared pytest fixtures."""
from pathlib import Path
import pytest


@pytest.fixture
def fixtures_dir() -> Path:
    return Path(__file__).parent.parent / "fixtures"
```

- [ ] **Step 6: Write `tests/test_smoke.py`**

```python
def test_package_imports():
    import perf_agent
    assert perf_agent.__version__ == "0.1.0"
```

- [ ] **Step 7: Write minimal `README.md`**

```markdown
# perf-agent

Direction-aware performance optimization workflow for Ascend kernels. Runs inside Claude Code.

## Install

    pip install -e ".[dev]"

## Status

Phase 1 — scaffolding. See `docs/superpowers/specs/2026-04-24-perf-agent-design.md`.
```

- [ ] **Step 8: Install and run smoke test**

```bash
pip install -e ".[dev]"
pytest -v
```
Expected: 1 passed.

- [ ] **Step 9: Run lint**

```bash
ruff check .
```
Expected: All checks passed.

- [ ] **Step 10: Commit**

```bash
git add pyproject.toml .gitignore .ruff.toml README.md src/ tests/
git commit -m "$(cat <<'EOF'
chore: scaffold project

pyproject + ruff + pytest baseline. Smoke test verifies the package imports.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 2: Pydantic Data Contracts

All inter-agent contracts. Each model file gets its own round-trip test using a JSON example from spec §9/§10. Validators are tested with negative examples.

**Files:**
- Create: `src/perf_agent/models/__init__.py`
- Create: `src/perf_agent/models/common.py`
- Create: `src/perf_agent/models/task_packet.py`
- Create: `src/perf_agent/models/diagnosis.py`
- Create: `src/perf_agent/models/plan.py`
- Create: `src/perf_agent/models/patch.py`
- Create: `src/perf_agent/models/eval.py`
- Create: `src/perf_agent/models/profile.py`
- Create: `src/perf_agent/models/judgment.py`
- Create: `src/perf_agent/models/stack.py`
- Create: `src/perf_agent/models/state.py`
- Create: `scripts/export_schemas.py`
- Create: `tests/test_models_roundtrip.py`

- [ ] **Step 1: Write failing test stub**

`tests/test_models_roundtrip.py`:

```python
"""Round-trip tests for all pydantic models. Fixtures derived from spec §9/§10."""
import pytest
from pydantic import ValidationError


def test_common_imports():
    from perf_agent.models.common import Direction, PatchStatus, TaskType, SourceLocation
    assert Direction.SCALAR == "scalar"
    assert PatchStatus.PROPOSED == "proposed"
    assert TaskType.DIAGNOSE == "diagnose"
    loc = SourceLocation(file="x.h", line_start=1, line_end=10)
    assert loc.line_end == 10
```

Run: `pytest tests/test_models_roundtrip.py -v` — Expected: ImportError / FAIL.

- [ ] **Step 2: Implement `models/common.py`**

```python
"""Shared enums and small types used across models."""
from enum import StrEnum
from pydantic import BaseModel, Field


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
```

- [ ] **Step 3: Implement `models/__init__.py`**

```python
"""Pydantic contracts. Import via perf_agent.models.<submodule>."""
```

- [ ] **Step 4: Run common test**

```bash
pytest tests/test_models_roundtrip.py::test_common_imports -v
```
Expected: PASS.

- [ ] **Step 5: Add diagnosis test + implementation**

Append to `tests/test_models_roundtrip.py`:

```python
def test_diagnosis_roundtrip():
    from perf_agent.models.diagnosis import Diagnosis
    payload = {
        "diagnosis_id": "baseline_perf_diagnosis",
        "enabled_directions": ["scalar"],
        "dominant_direction": "scalar",
        "direction_scores": {"scalar": 0.82, "transfer": "not_enabled"},
        "directions": {
            "scalar": {
                "bottleneck_type": "scalar_overhead",
                "score": 0.82,
                "metrics": {"total_est_cycles": 3100, "addr_calc_count": 380},
                "regions": [{
                    "name": "calc_offset",
                    "score": 0.86,
                    "metrics": {"est_cycles": 1100, "addr_calc_count": 180},
                    "source_locations": [{"file": "op_kernel/sfa_mla.h", "line_start": 920, "line_end": 980}],
                    "candidate_actions": ["hoist_loop_invariant", "cache_common_offset"],
                }],
            }
        },
    }
    d = Diagnosis.model_validate(payload)
    assert d.dominant_direction == "scalar"
    assert d.directions["scalar"].regions[0].name == "calc_offset"
    assert d.model_dump(mode="json") == {**payload, "dominant_direction": "scalar"}


def test_diagnosis_rejects_disabled_direction_in_directions_dict():
    from perf_agent.models.diagnosis import Diagnosis
    bad = {
        "diagnosis_id": "x",
        "enabled_directions": ["scalar"],
        "dominant_direction": "scalar",
        "direction_scores": {"scalar": 0.5, "transfer": "not_enabled"},
        "directions": {
            "scalar": {"bottleneck_type": "x", "score": 0.5, "metrics": {}, "regions": []},
            "transfer": {"bottleneck_type": "y", "score": 0.3, "metrics": {}, "regions": []},
        },
    }
    with pytest.raises(ValidationError, match="not enabled"):
        Diagnosis.model_validate(bad)
```

`src/perf_agent/models/diagnosis.py`:

```python
"""Diagnosis output produced by the diagnose subagent."""
from typing import Literal
from pydantic import BaseModel, Field, model_validator
from .common import Direction, SourceLocation


class Region(BaseModel):
    name: str
    score: float = Field(ge=0.0, le=1.0)
    metrics: dict[str, int | float]
    source_locations: list[SourceLocation]
    candidate_actions: list[str]


class DirectionDiagnosis(BaseModel):
    bottleneck_type: str
    score: float = Field(ge=0.0, le=1.0)
    metrics: dict[str, int | float]
    regions: list[Region]


DirectionScore = float | Literal["not_enabled"]


class Diagnosis(BaseModel):
    diagnosis_id: str
    enabled_directions: list[Direction]
    dominant_direction: Direction | Literal["unknown"]
    direction_scores: dict[str, DirectionScore]
    directions: dict[Direction, DirectionDiagnosis]

    @model_validator(mode="after")
    def _disabled_direction_must_not_appear_in_directions(self) -> "Diagnosis":
        enabled = set(self.enabled_directions)
        for d in self.directions:
            if d not in enabled:
                raise ValueError(f"direction {d!r} appears in directions but is not enabled")
        return self
```

Run: `pytest tests/test_models_roundtrip.py -v -k diagnosis`
Expected: 2 passed.

- [ ] **Step 6: Add plan test + implementation**

Append:

```python
def test_plan_roundtrip_and_validators():
    from perf_agent.models.plan import Plan
    payload = {
        "plan_id": "plan_epoch_001",
        "selected_direction": "scalar",
        "selection_reason": "scalar dominant",
        "families": [{
            "family_id": "scalar_reduce_addr_calc_v1",
            "direction": "scalar",
            "target_bottleneck": "addr_calc_overhead",
            "target_region": "calc_offset",
            "hypothesis": "Repeated address arithmetic.",
            "actions": ["hoist_loop_invariant", "cache_common_offset"],
            "expected_target_metric": "scalar_cycles",
            "risk": "medium",
            "composability": "high",
        }],
        "patch_specs": [{
            "patch_id": "patch_001",
            "family_id": "scalar_reduce_addr_calc_v1",
            "direction": "scalar",
            "action": "hoist_loop_invariant",
            "target_region": "calc_offset",
            "target_metric": "scalar_cycles",
            "source_locations": [{"file": "op_kernel/sfa_mla.h", "line_start": 920, "line_end": 980}],
            "constraints": ["preserve_algorithm_semantics"],
            "expected_effect": {"target_metric_delta_pct": -5},
        }],
    }
    p = Plan.model_validate(payload)
    assert p.patch_specs[0].patch_id == "patch_001"

    # Validator: family_id must exist
    bad = {**payload, "patch_specs": [{**payload["patch_specs"][0], "family_id": "nope"}]}
    with pytest.raises(ValidationError, match="family_id"):
        Plan.model_validate(bad)

    # Validator: action must be in family.actions
    bad2 = {**payload, "patch_specs": [{**payload["patch_specs"][0], "action": "merge_guard"}]}
    with pytest.raises(ValidationError, match="action"):
        Plan.model_validate(bad2)
```

`src/perf_agent/models/plan.py`:

```python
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
```

Run: `pytest tests/test_models_roundtrip.py -v -k plan`
Expected: 1 passed.

- [ ] **Step 7: Add patch + rewrite models**

Append test:

```python
def test_patch_meta_and_rewrite_summary():
    from perf_agent.models.patch import PatchMeta, RewriteSummary
    meta = PatchMeta(
        patch_id="patch_001", direction="scalar",
        family_id="scalar_reduce_addr_calc_v1", action="hoist_loop_invariant",
        target_region="calc_offset", target_metric="scalar_cycles",
        files_touched=["op_kernel/sfa_mla.h"],
        touch_fingerprint=["op_kernel/sfa_mla.h:920-980:calc_offset"],
        dependencies=[], conflicts_with=[],
        composability="high", risk="medium",
    )
    assert meta.files_touched == ["op_kernel/sfa_mla.h"]

    summary = RewriteSummary(
        patch_id="patch_001", status="applied", reason="ok",
        files_touched=["op_kernel/sfa_mla.h"],
        diff_lines_added=12, diff_lines_removed=4,
    )
    assert summary.status == "applied"
```

`src/perf_agent/models/patch.py`:

```python
"""Patch metadata and rewrite summary."""
from typing import Literal
from pydantic import BaseModel
from .common import Direction, RiskLevel


class PatchMeta(BaseModel):
    patch_id: str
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
```

Run: `pytest tests/test_models_roundtrip.py -v -k patch_meta`
Expected: PASS.

- [ ] **Step 8: Add eval + profile models**

Append test:

```python
def test_eval_result_roundtrip():
    from perf_agent.models.eval import EvalResult
    payload = {
        "patch_id": "patch_001",
        "direction": "scalar",
        "compile": "pass",
        "correctness": {
            "primary_case": "pass",
            "guard_cases": {"small_seq_case": "pass", "tail_shape_case": "pass"},
        },
        "performance": {
            "baseline_us": 138.2, "candidate_us": 136.9, "delta_pct": 0.94,
            "repeat": 7, "warmup": 3, "metric": "p50_latency", "noise_level_pct": 1.1,
        },
        "target_metric": {"name": "scalar_cycles", "static_delta_pct": -8.5, "profile_delta_pct": "not_profiled"},
        "side_effects": {"transfer": "unknown", "pipeline": "unknown", "register_pressure": "unknown"},
        "logs": {"compile_log": "x.log", "correctness_log": "y.log", "perf_log": "z.log"},
    }
    e = EvalResult.model_validate(payload)
    assert e.performance.delta_pct == 0.94
    assert e.target_metric.profile_delta_pct == "not_profiled"


def test_profile_summary_roundtrip():
    from perf_agent.models.profile import ProfileSummary
    payload = {
        "profile_id": "patch_001_profile",
        "patch_id": "patch_001",
        "direction": "scalar",
        "path_cost_model": {"scalar_cycles": 15800, "sync_cycles": 900},
        "target_metric_diff": {"metric": "scalar_cycles", "baseline": 18200, "candidate": 15800, "delta_pct": -13.2},
        "confidence": {"level": "medium", "sample_count": 5, "noise_level_pct": 1.4, "is_statistically_significant": True},
        "verdict": {"target_metric_improved": True, "target_hotspot_hit": True, "bottleneck_shift": "scalar_to_transfer_possible"},
    }
    p = ProfileSummary.model_validate(payload)
    assert p.verdict.target_metric_improved is True
```

`src/perf_agent/models/eval.py`:

```python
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
```

`src/perf_agent/models/profile.py`:

```python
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
```

Run: `pytest tests/test_models_roundtrip.py -v -k "eval_result or profile_summary"`
Expected: 2 passed.

- [ ] **Step 9: Add judgment + stack models**

Append test:

```python
def test_judgment_and_stack():
    from perf_agent.models.judgment import Judgment
    from perf_agent.models.stack import StackSpec
    j = Judgment.model_validate({
        "patch_id": "patch_001",
        "status": "accepted_partial_static",
        "reasoning": {"compile_pass": True, "correctness_pass": True, "target_metric_improved": True,
                      "profiled": False, "perf_non_regressive": True, "composable": True},
        "family_update": {"family_id": "scalar_reduce_addr_calc_v1",
                          "belief_score_delta": 0.05, "next_policy": "profile_this_patch_before_stack"},
        "recommendations": ["run_profile", "keep_in_partial_pool"],
    })
    assert j.status == "accepted_partial_static"

    s = StackSpec.model_validate({
        "stack_id": "stack_001", "base_commit": "abc123",
        "patches": ["patch_001", "patch_004"], "directions": ["scalar"],
        "composition_type": "same_direction",
        "apply_order": ["patch_001", "patch_004"],
        "selection_reason": ["both partial", "no conflicts"], "risk": ["lifetime"],
        "status": "pending_apply",
    })
    assert s.apply_order == ["patch_001", "patch_004"]

    with pytest.raises(ValidationError, match="apply_order"):
        StackSpec.model_validate({**s.model_dump(), "apply_order": ["patch_001"]})

    with pytest.raises(ValidationError, match="composition_type"):
        StackSpec.model_validate({**s.model_dump(), "directions": ["scalar", "transfer"]})
```

`src/perf_agent/models/judgment.py`:

```python
"""Judgment produced by judge-stack subagent."""
from pydantic import BaseModel
from .common import PatchStatus


class FamilyUpdate(BaseModel):
    family_id: str
    belief_score_delta: float
    next_policy: str


class Judgment(BaseModel):
    patch_id: str
    status: PatchStatus
    reasoning: dict[str, bool]
    family_update: FamilyUpdate
    recommendations: list[str]
```

`src/perf_agent/models/stack.py`:

```python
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

    @model_validator(mode="after")
    def _consistent(self) -> "StackSpec":
        if sorted(self.apply_order) != sorted(self.patches):
            raise ValueError("apply_order must be a permutation of patches")
        expected = "same_direction" if len(set(self.directions)) == 1 else "cross_direction"
        if self.composition_type != expected:
            raise ValueError(f"composition_type {self.composition_type!r} inconsistent with directions {self.directions}")
        return self
```

Run: `pytest tests/test_models_roundtrip.py -v -k "judgment_and_stack"`
Expected: PASS.

- [ ] **Step 10: Add task_packet discriminated union**

Append test:

```python
def test_task_packet_discriminator():
    from perf_agent.models.task_packet import load_task_packet
    diag = {"task_id": "d1", "type": "diagnose", "enabled_directions": ["scalar"],
            "source_roots": ["op_kernel/"], "entry_files": ["sfa_mla.h"],
            "benchmark_case": "case1", "output_file": "out.json"}
    p = load_task_packet(diag)
    assert p.type == "diagnose"
    assert p.benchmark_case == "case1"
```

`src/perf_agent/models/task_packet.py`:

```python
"""Task packets — one per subagent invocation."""
from typing import Literal, Annotated, Union, Any
from pydantic import BaseModel, Field, TypeAdapter
from .common import Direction, TaskType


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


class SourceLocationRef(BaseModel):
    file: str
    line_start: int
    line_end: int


class RewriteTask(TaskPacketBase):
    type: Literal[TaskType.REWRITE] = TaskType.REWRITE
    patch_id: str
    direction: Direction
    family_id: str
    action: str
    target_region: str
    target_metric: str
    worktree: str
    source_locations: list[SourceLocationRef]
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


class StackTask(TaskPacketBase):
    type: Literal[TaskType.STACK] = TaskType.STACK
    stack_id: str
    patches: list[str]
    worktree: str
    output_stack_spec: str


TaskPacket = Annotated[
    Union[DiagnoseTask, PlanTask, RewriteTask, EvalTask, JudgeTask, StackTask],
    Field(discriminator="type"),
]

_adapter: TypeAdapter[TaskPacket] = TypeAdapter(TaskPacket)


def load_task_packet(data: dict[str, Any]) -> TaskPacket:
    return _adapter.validate_python(data)
```

Run: `pytest tests/test_models_roundtrip.py -v -k task_packet`
Expected: PASS.

- [ ] **Step 11: Add state models**

Append test:

```python
def test_state_models():
    from perf_agent.models.state import RunState, FamilyRegistry, SummaryLatest
    rs = RunState.model_validate({
        "task_id": "perf_opt_sfa_mla_001", "phase": "baseline_diagnosis",
        "epoch_id": 0, "baseline_commit": "abc123",
        "enabled_directions": ["scalar"], "current_direction": "scalar",
        "next_tasks": ["task_packets/diagnose/x.json"],
        "budgets": {"max_patches_per_epoch": 4, "max_profile_runs_per_epoch": 2,
                    "max_stack_trials_per_epoch": 2, "max_failed_rewrites_per_family": 3},
    })
    assert rs.epoch_id == 0

    fr = FamilyRegistry.model_validate({
        "scalar_x": {"family_id": "scalar_x", "direction": "scalar",
                     "target_bottleneck": "x", "target_region": "y",
                     "status": "promising", "belief_score": 0.6, "attempts": 0,
                     "accepted_partial_static": 0, "accepted_partial_profiled": 0,
                     "accepted_final": 0, "recent_failure_modes": [], "next_policy": "continue"}
    })
    assert "scalar_x" in fr.root

    s = SummaryLatest.model_validate({
        "epoch_id": 0, "enabled_directions": ["scalar"],
        "dominant_direction": "unknown", "dominant_hotspot": "unknown",
        "best_family": "unknown", "active_partial_patches": [],
        "recent_failures": [], "next_recommendations": ["run baseline diagnosis"],
    })
    assert s.epoch_id == 0
```

`src/perf_agent/models/state.py`:

```python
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
    belief_score: float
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
```

Run: `pytest tests/test_models_roundtrip.py -v -k state`
Expected: PASS.

- [ ] **Step 12: Write `scripts/export_schemas.py`**

```python
"""Export pydantic JSON schemas to directions/<name>/diagnosis_schema.json etc."""
from __future__ import annotations
import json
from pathlib import Path

from perf_agent.models.diagnosis import DirectionDiagnosis


def main() -> None:
    repo = Path(__file__).parent.parent
    target = repo / "directions" / "scalar" / "diagnosis_schema.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(DirectionDiagnosis.model_json_schema(), indent=2))
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 13: Run full test suite and lint**

```bash
pytest -v && ruff check . && mypy src/perf_agent
```
Expected: all green.

- [ ] **Step 14: Commit**

```bash
git add src/perf_agent/models/ scripts/export_schemas.py tests/test_models_roundtrip.py
git commit -m "$(cat <<'EOF'
feat(models): pydantic contracts for all subagent IO

Adds models/ package covering: common enums, task_packet discriminated
union, diagnosis (with disabled-direction validator), plan (with
patch-spec consistency validators), patch meta, rewrite summary, eval
result, profile summary, judgment, stack spec (with apply_order/
composition_type validators), and state files (RunState + 3 registries
+ SummaryLatest).

Round-trip tests use payloads taken from the spec §9/§10 examples.
Negative tests cover the validators.

scripts/export_schemas.py emits directions/scalar/diagnosis_schema.json
from DirectionDiagnosis so the schema file is never hand-written.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 3: Scalar Direction Plugin

**Files:**
- Create: `directions/README.md`
- Create: `directions/scalar/direction.json`
- Create: `directions/scalar/actions.json`
- Create: `directions/scalar/rewrite_rules.md`
- Create: `directions/scalar/planner_prompt.md`
- Create: `directions/scalar/judge_rules.md`
- Create: `src/perf_agent/directions/__init__.py`
- Create: `src/perf_agent/directions/loader.py`
- Create: `tests/test_directions_loader.py`
- Run: `python scripts/export_schemas.py` to produce `directions/scalar/diagnosis_schema.json`

- [ ] **Step 1: Write failing test**

`tests/test_directions_loader.py`:

```python
import json
import pytest


def test_load_scalar_plugin():
    from perf_agent.directions.loader import load_direction
    p = load_direction("scalar")
    assert p.direction == "scalar"
    assert p.enabled_in_v1 is True
    assert "hoist_loop_invariant" in p.allowed_actions
    assert set(p.actions.keys()).issubset(set(p.allowed_actions))
    assert p.rewrite_rules_path.is_file()
    assert p.planner_prompt_path.is_file()
    assert p.judge_rules_path.is_file()


def test_actions_subset_of_allowed(tmp_path):
    """Loader rejects actions.json keys not declared in direction.json.allowed_actions."""
    from perf_agent.directions.loader import load_direction
    d = tmp_path / "directions" / "bad"
    d.mkdir(parents=True)
    (d / "direction.json").write_text(json.dumps({
        "direction": "scalar", "enabled_in_v1": True,
        "target_metrics": [], "allowed_actions": ["a"], "forbidden_changes": [],
    }))
    (d / "actions.json").write_text(json.dumps({
        "a": {"applies_when": [], "expected_effect": {}, "risks": [], "composability": "high"},
        "b": {"applies_when": [], "expected_effect": {}, "risks": [], "composability": "high"},
    }))
    (d / "rewrite_rules.md").write_text("x")
    (d / "planner_prompt.md").write_text("x")
    (d / "judge_rules.md").write_text("x")
    with pytest.raises(ValueError, match="not in allowed_actions"):
        load_direction("bad", root=tmp_path / "directions")


def test_missing_file_message_is_readable(tmp_path):
    from perf_agent.directions.loader import load_direction
    with pytest.raises(FileNotFoundError, match="direction.json"):
        load_direction("nonexistent", root=tmp_path)
```

Run: `pytest tests/test_directions_loader.py -v`
Expected: ImportError / FAIL.

- [ ] **Step 2: Write `directions/scalar/direction.json` (spec §8 verbatim)**

```json
{
  "direction": "scalar",
  "enabled_in_v1": true,
  "target_metrics": [
    "scalar_cycles", "addr_calc_count", "branch_count",
    "loop_ctrl_count", "sync_ctrl_count", "tail_guard_count"
  ],
  "allowed_actions": [
    "hoist_loop_invariant", "cache_common_offset", "merge_guard",
    "simplify_tail_check", "simplify_sync_sequence", "reduce_loop_ctrl"
  ],
  "forbidden_changes": [
    "major_tiling_change", "major_layout_change",
    "parallel_mapping_change", "algorithm_semantics_change"
  ]
}
```

- [ ] **Step 3: Write `directions/scalar/actions.json` (spec §8 + 3 補全)**

```json
{
  "hoist_loop_invariant": {
    "applies_when": ["addr_calc_count high", "expression loop invariant", "region inside hot loop"],
    "expected_effect": {"addr_calc_count": "decrease", "scalar_cycles": "decrease"},
    "risks": ["offset semantics changed", "tail path mismatch"],
    "composability": "high"
  },
  "cache_common_offset": {
    "applies_when": ["same offset expression repeated", "source region has repeated addr calc"],
    "expected_effect": {"addr_calc_count": "decrease"},
    "risks": ["cache variable lifetime too wide", "wrong branch-specific offset"],
    "composability": "high"
  },
  "merge_guard": {
    "applies_when": ["branch_count high", "tail_guard_count high"],
    "expected_effect": {"branch_count": "decrease", "tail_guard_count": "decrease"},
    "risks": ["boundary condition changed"],
    "composability": "medium"
  },
  "simplify_tail_check": {
    "applies_when": ["tail_guard_count high", "guard expression statically derivable"],
    "expected_effect": {"tail_guard_count": "decrease", "branch_count": "decrease"},
    "risks": ["boundary element missed"],
    "composability": "medium"
  },
  "simplify_sync_sequence": {
    "applies_when": ["sync_ctrl_count high", "no dependency switch between adjacent syncs"],
    "expected_effect": {"sync_ctrl_count": "decrease"},
    "risks": ["cross-stage event lost", "may change pipeline order"],
    "composability": "low"
  },
  "reduce_loop_ctrl": {
    "applies_when": ["loop_ctrl_count high", "loop bounds known"],
    "expected_effect": {"loop_ctrl_count": "decrease", "scalar_cycles": "decrease"},
    "risks": ["instruction cache pressure from unrolling", "tail loop missed"],
    "composability": "high"
  }
}
```

- [ ] **Step 4: Write `directions/scalar/rewrite_rules.md` (spec §8)**

```markdown
# Scalar Rewrite Rules

Allowed actions: hoist_loop_invariant, cache_common_offset, merge_guard,
simplify_tail_check, simplify_sync_sequence, reduce_loop_ctrl.

General rules:
1. Preserve algorithm semantics.
2. Do not change tiling, layout, or parallel mapping.
3. Only change local scalar/control/address-computation code.
4. Prefer introducing local const variables over broad refactors.
5. Avoid increasing live ranges too much.
6. If tail behavior differs across branches, do not merge guards unless clearly equivalent.
7. If event ordering is involved, preserve ordering unless the patch spec explicitly targets sync simplification.
```

- [ ] **Step 5: Write `directions/scalar/planner_prompt.md`**

```markdown
# Scalar Direction — Planner Guidance

Apply when scalar is the selected direction.

Selection threshold:
- Choose scalar only if direction_scores.scalar >= 0.6, otherwise selection_reason
  must explicitly justify the deviation.

Family naming:
- Use snake_case `scalar_<bottleneck-keyword>_v<n>`, e.g. `scalar_reduce_addr_calc_v1`.

Family composition:
- Multiple actions targeting the same region MAY belong to one family.
- Actions targeting different regions MUST be split into separate families.

V1 forbidden:
- Do not propose anything in `forbidden_changes` from direction.json.
- Do not propose tiling/layout/parallel/buffer changes even if they look beneficial.
```

- [ ] **Step 6: Write `directions/scalar/judge_rules.md`**

```markdown
# Scalar Direction — Judge Decision Table

Inputs: EvalResult, optional ProfileSummary, PatchMeta, FamilyRegistry.

| Conditions                                                                                                              | Status                              | Recommendations                          |
|-------------------------------------------------------------------------------------------------------------------------|-------------------------------------|------------------------------------------|
| compile fail OR correctness fail                                                                                        | rejected                            | append failure mode to family            |
| compile pass + correctness pass + target_metric.static_delta_pct <= -3 + performance.delta_pct >= -1 + not profiled     | accepted_partial_static             | run_profile, keep_in_partial_pool        |
| above + profiled + profile.target_metric_diff.delta_pct <= -5 + confidence.is_statistically_significant                  | accepted_partial_profiled           | consider_for_stack                       |
| performance.delta_pct >= 5 + correctness pass                                                                            | accepted_final                      | promote                                   |
| target_metric not improved AND performance non-regressive                                                                | validated_local                     | low_priority_keep                        |

Bottleneck-shift signal:
- If profile.verdict.bottleneck_shift mentions transfer/pipeline,
  append `"diagnose_after_patch:transfer"` (or pipeline) to recommendations.

Stack composition:
- Combine only patches with non-overlapping touch_fingerprint and no entries in conflicts_with.
- Prefer mixing actions whose expected_effect targets distinct metrics.
```

- [ ] **Step 7: Write `directions/README.md`**

```markdown
# Direction Plugins

Each direction is a folder under `directions/<name>/` containing exactly six files:

| file                    | purpose                                                          |
|-------------------------|------------------------------------------------------------------|
| direction.json          | metadata: enabled, target_metrics, allowed_actions, forbidden    |
| actions.json            | per-action applies_when / expected_effect / risks / composability|
| diagnosis_schema.json   | auto-generated by scripts/export_schemas.py — do not edit        |
| rewrite_rules.md        | hard rules read by Rewrite Agent before editing                  |
| planner_prompt.md       | guidance appended to Plan Agent when this direction is selected  |
| judge_rules.md          | decision table consulted by Judge Agent                          |

Loader requires actions.json keys ⊆ direction.json.allowed_actions.
```

- [ ] **Step 8: Write `src/perf_agent/directions/__init__.py`**

```python
"""Direction plugin loading."""
```

- [ ] **Step 9: Write `src/perf_agent/directions/loader.py`**

```python
"""Load direction plugins from directions/<name>/."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Literal
from pydantic import BaseModel

from perf_agent.models.common import Direction


class ActionSpec(BaseModel):
    applies_when: list[str]
    expected_effect: dict[str, str]
    risks: list[str]
    composability: Literal["low", "medium", "high"]


class DirectionPlugin(BaseModel):
    direction: Direction
    enabled_in_v1: bool
    target_metrics: list[str]
    allowed_actions: list[str]
    forbidden_changes: list[str]
    actions: dict[str, ActionSpec]
    rewrite_rules_path: Path
    planner_prompt_path: Path
    judge_rules_path: Path

    model_config = {"arbitrary_types_allowed": True}


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ROOT = REPO_ROOT / "directions"


def load_direction(name: str, root: Path = DEFAULT_ROOT) -> DirectionPlugin:
    base = root / name
    direction_file = base / "direction.json"
    if not direction_file.is_file():
        raise FileNotFoundError(f"direction.json not found at {direction_file}")
    actions_file = base / "actions.json"
    if not actions_file.is_file():
        raise FileNotFoundError(f"actions.json not found at {actions_file}")

    direction_data = json.loads(direction_file.read_text())
    actions_data = json.loads(actions_file.read_text())

    extra = set(actions_data) - set(direction_data["allowed_actions"])
    if extra:
        raise ValueError(f"actions {sorted(extra)} not in allowed_actions for direction {name!r}")

    rewrite_path = base / "rewrite_rules.md"
    planner_path = base / "planner_prompt.md"
    judge_path = base / "judge_rules.md"
    for p in (rewrite_path, planner_path, judge_path):
        if not p.is_file():
            raise FileNotFoundError(f"missing {p}")

    return DirectionPlugin(
        direction=direction_data["direction"],
        enabled_in_v1=direction_data["enabled_in_v1"],
        target_metrics=direction_data["target_metrics"],
        allowed_actions=direction_data["allowed_actions"],
        forbidden_changes=direction_data["forbidden_changes"],
        actions={k: ActionSpec.model_validate(v) for k, v in actions_data.items()},
        rewrite_rules_path=rewrite_path,
        planner_prompt_path=planner_path,
        judge_rules_path=judge_path,
    )
```

- [ ] **Step 10: Run `scripts/export_schemas.py`**

```bash
python scripts/export_schemas.py
```
Expected: `wrote .../directions/scalar/diagnosis_schema.json`.

- [ ] **Step 11: Run direction tests**

```bash
pytest tests/test_directions_loader.py -v
```
Expected: 3 passed.

- [ ] **Step 12: Commit**

```bash
git add directions/ src/perf_agent/directions/ tests/test_directions_loader.py
git commit -m "$(cat <<'EOF'
feat(directions): scalar plugin + loader

directions/scalar/ contains direction.json (spec §8 verbatim),
actions.json with all six allowed actions specified, rewrite_rules.md,
planner_prompt.md, judge_rules.md, plus auto-generated
diagnosis_schema.json.

loader.py validates actions.json keys are a subset of
direction.json.allowed_actions and that all six required files exist.

directions/README.md documents how to add a new direction.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 4: Worktree Management Tool

**Files:**
- Create: `src/perf_agent/tools/__init__.py`
- Create: `src/perf_agent/tools/worktree.py`
- Create: `src/perf_agent/cli/__init__.py`
- Create: `src/perf_agent/cli/worktree.py`
- Create: `tools/manage_worktree.py`
- Create: `tests/test_worktree.py`

- [ ] **Step 1: Write failing test**

`tests/test_worktree.py`:

```python
import json
import subprocess
from pathlib import Path
import pytest


def _init_repo(path: Path) -> str:
    """Init a git repo with one commit; return commit SHA."""
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "t"], check=True)
    (path / "README.md").write_text("hi")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "init"], check=True)
    sha = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    return sha


def test_create_lists_status_remove(tmp_path):
    from perf_agent.tools.worktree import create, list_worktrees, status, remove
    repo = tmp_path / "repo"
    sha = _init_repo(repo)

    wt = tmp_path / "wt1"
    create(repo=repo, commit=sha, worktree=wt, patch_id="patch_001")

    assert wt.is_dir()
    meta = json.loads((wt / ".perf_agent_meta.json").read_text())
    assert meta["base_commit"] == sha
    assert meta["patch_id"] == "patch_001"

    listed = list_worktrees(repo=repo)
    assert any(Path(p).resolve() == wt.resolve() for p in listed)

    st = status(worktree=wt)
    assert st.clean is True
    assert st.head == sha

    remove(worktree=wt)
    assert not wt.exists()


def test_status_detects_dirty(tmp_path):
    from perf_agent.tools.worktree import create, status
    repo = tmp_path / "repo"
    sha = _init_repo(repo)
    wt = tmp_path / "wt1"
    create(repo=repo, commit=sha, worktree=wt, patch_id="p1")
    (wt / "new.txt").write_text("x")
    st = status(worktree=wt)
    assert st.clean is False
```

Run: `pytest tests/test_worktree.py -v`
Expected: ImportError / FAIL.

- [ ] **Step 2: Implement `src/perf_agent/tools/__init__.py` (empty)**

```python
"""Tool implementations (business logic). CLI wrappers live in perf_agent.cli."""
```

- [ ] **Step 3: Implement `src/perf_agent/tools/worktree.py`**

```python
"""Git worktree management."""
from __future__ import annotations
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from pydantic import BaseModel


META_FILENAME = ".perf_agent_meta.json"


class WorktreeMeta(BaseModel):
    base_commit: str
    created_at: str
    patch_id: str | None = None


class WorktreeStatus(BaseModel):
    clean: bool
    head: str
    untracked: list[str]
    modified: list[str]


def _git(args: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
    )
    return result.stdout


def create(*, repo: Path, commit: str, worktree: Path, patch_id: str | None = None) -> None:
    """Create a worktree at `worktree` from `repo` checked out to `commit`."""
    worktree = worktree.resolve()
    worktree.parent.mkdir(parents=True, exist_ok=True)
    _git(["worktree", "add", "--detach", str(worktree), commit], cwd=repo)
    meta = WorktreeMeta(
        base_commit=commit,
        created_at=datetime.now(timezone.utc).isoformat(),
        patch_id=patch_id,
    )
    (worktree / META_FILENAME).write_text(meta.model_dump_json(indent=2))


def list_worktrees(*, repo: Path) -> list[str]:
    """List worktree paths registered with `repo`."""
    out = _git(["worktree", "list", "--porcelain"], cwd=repo)
    paths = []
    for line in out.splitlines():
        if line.startswith("worktree "):
            paths.append(line.removeprefix("worktree ").strip())
    return paths


def status(*, worktree: Path) -> WorktreeStatus:
    head = _git(["rev-parse", "HEAD"], cwd=worktree).strip()
    porcelain = _git(["status", "--porcelain"], cwd=worktree)
    untracked, modified = [], []
    for line in porcelain.splitlines():
        if line.startswith("?? "):
            path = line[3:].strip()
            if path != META_FILENAME:
                untracked.append(path)
        elif line.strip():
            modified.append(line[3:].strip())
    return WorktreeStatus(
        clean=not untracked and not modified,
        head=head, untracked=untracked, modified=modified,
    )


def remove(*, worktree: Path, force: bool = False) -> None:
    args = ["worktree", "remove", str(worktree.resolve())]
    if force:
        args.insert(2, "--force")
    try:
        _git(args, cwd=worktree.parent)
    except subprocess.CalledProcessError:
        # Fall back: nuke the directory if git refuses (uncommitted changes)
        if worktree.exists():
            shutil.rmtree(worktree)
```

- [ ] **Step 4: Implement `src/perf_agent/cli/__init__.py`**

```python
"""Typer CLI wrappers around perf_agent.tools."""
```

- [ ] **Step 5: Implement `src/perf_agent/cli/worktree.py`**

```python
"""CLI for worktree management."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools import worktree as wt

app = typer.Typer(no_args_is_help=True)


@app.command("create")
def cli_create(
    repo: Path = typer.Option(..., exists=True, file_okay=False),
    commit: str = typer.Option(...),
    worktree: Path = typer.Option(...),
    patch_id: str | None = typer.Option(None, "--patch-id"),
) -> None:
    wt.create(repo=repo, commit=commit, worktree=worktree, patch_id=patch_id)
    typer.echo(f"created worktree at {worktree}")


@app.command("list")
def cli_list(repo: Path = typer.Option(..., exists=True, file_okay=False)) -> None:
    for p in wt.list_worktrees(repo=repo):
        typer.echo(p)


@app.command("status")
def cli_status(worktree: Path = typer.Option(..., exists=True, file_okay=False)) -> None:
    typer.echo(wt.status(worktree=worktree).model_dump_json(indent=2))


@app.command("remove")
def cli_remove(
    worktree: Path = typer.Option(..., exists=True, file_okay=False),
    force: bool = typer.Option(False, "--force"),
) -> None:
    wt.remove(worktree=worktree, force=force)
    typer.echo(f"removed {worktree}")


if __name__ == "__main__":
    app()
```

- [ ] **Step 6: Write the thin shell `tools/manage_worktree.py`**

```python
"""Thin shell — see src/perf_agent/cli/worktree.py."""
from perf_agent.cli.worktree import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 7: Run tests**

```bash
pytest tests/test_worktree.py -v
```
Expected: 2 passed.

- [ ] **Step 8: Smoke-test CLI**

```bash
python tools/manage_worktree.py --help
```
Expected: typer help screen lists create/list/status/remove.

- [ ] **Step 9: Commit**

```bash
git add src/perf_agent/tools/__init__.py src/perf_agent/tools/worktree.py \
        src/perf_agent/cli/__init__.py src/perf_agent/cli/worktree.py \
        tools/manage_worktree.py tests/test_worktree.py
git commit -m "$(cat <<'EOF'
feat(tools): worktree management

manage_worktree create/list/status/remove backed by `git worktree`.
Each worktree gets a .perf_agent_meta.json recording base_commit,
created_at, and patch_id for recovery.

Status detects untracked + modified files and ignores the meta file.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 5: Patch Stack Apply Tool

**Files:**
- Create: `src/perf_agent/tools/patch_stack.py`
- Create: `src/perf_agent/cli/patch_stack.py`
- Create: `tools/apply_patch_stack.py`
- Create: `tests/test_patch_stack.py`

- [ ] **Step 1: Write failing test**

`tests/test_patch_stack.py`:

```python
import json
import subprocess
from pathlib import Path
import pytest


def _init_repo(path: Path, content: str = "line1\nline2\nline3\n") -> str:
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "t"], check=True)
    (path / "f.txt").write_text(content)
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "init"], check=True)
    return subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _make_diff(repo: Path, edit_fn, message: str, out: Path) -> None:
    """Apply edit_fn(repo), produce diff vs HEAD, write to out, then reset."""
    edit_fn(repo)
    diff = subprocess.run(
        ["git", "-C", str(repo), "diff", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout
    out.write_text(diff)
    subprocess.run(["git", "-C", str(repo), "checkout", "--", "."], check=True)


def test_apply_stack_in_order(tmp_path):
    from perf_agent.tools.patch_stack import apply_stack

    repo = tmp_path / "repo"
    sha = _init_repo(repo)

    p1 = tmp_path / "p1.diff"
    p2 = tmp_path / "p2.diff"
    _make_diff(repo, lambda r: (r / "f.txt").write_text("line1\nLINE2\nline3\n"), "p1", p1)
    _make_diff(repo, lambda r: (r / "g.txt").write_text("new\n"), "p2", p2)

    stack_dir = tmp_path / "patches"
    stack_dir.mkdir()
    (stack_dir / "patch_001").mkdir()
    (stack_dir / "patch_002").mkdir()
    (stack_dir / "patch_001" / "patch.diff").write_text(p1.read_text())
    (stack_dir / "patch_002" / "patch.diff").write_text(p2.read_text())

    stack = {
        "stack_id": "stack_001", "base_commit": sha,
        "patches": ["patch_001", "patch_002"], "directions": ["scalar"],
        "composition_type": "same_direction",
        "apply_order": ["patch_001", "patch_002"],
        "selection_reason": ["test"], "risk": [], "status": "pending_apply",
    }
    stack_file = tmp_path / "stack_001.json"
    stack_file.write_text(json.dumps(stack))

    apply_stack(stack_file=stack_file, worktree=repo, patches_dir=stack_dir, dry_run=False)

    assert (repo / "g.txt").read_text() == "new\n"
    assert "LINE2" in (repo / "f.txt").read_text()
    updated = json.loads(stack_file.read_text())
    assert updated["status"] == "applied"


def test_apply_stack_conflict_writes_failure(tmp_path):
    from perf_agent.tools.patch_stack import apply_stack

    repo = tmp_path / "repo"
    sha = _init_repo(repo)

    p1 = tmp_path / "p1.diff"
    p2 = tmp_path / "p2.diff"
    _make_diff(repo, lambda r: (r / "f.txt").write_text("X\nline2\nline3\n"), "p1", p1)
    _make_diff(repo, lambda r: (r / "f.txt").write_text("Y\nline2\nline3\n"), "p2", p2)

    pdir = tmp_path / "patches"
    (pdir / "p1").mkdir(parents=True)
    (pdir / "p2").mkdir(parents=True)
    (pdir / "p1" / "patch.diff").write_text(p1.read_text())
    (pdir / "p2" / "patch.diff").write_text(p2.read_text())

    stack = {
        "stack_id": "s2", "base_commit": sha,
        "patches": ["p1", "p2"], "directions": ["scalar"],
        "composition_type": "same_direction",
        "apply_order": ["p1", "p2"],
        "selection_reason": ["x"], "risk": [], "status": "pending_apply",
    }
    sf = tmp_path / "s2.json"
    sf.write_text(json.dumps(stack))

    apply_stack(stack_file=sf, worktree=repo, patches_dir=pdir, dry_run=True)

    failure = sf.with_suffix(".apply_failure.json")
    assert failure.is_file()
    fail_data = json.loads(failure.read_text())
    assert fail_data["failed_patch_id"] == "p2"
```

Run: `pytest tests/test_patch_stack.py -v`
Expected: ImportError / FAIL.

- [ ] **Step 2: Implement `src/perf_agent/tools/patch_stack.py`**

```python
"""Apply a patch stack to a worktree."""
from __future__ import annotations
import json
import subprocess
from pathlib import Path

from perf_agent.models.stack import StackSpec


class StackApplyError(Exception):
    pass


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def apply_stack(*, stack_file: Path, worktree: Path, patches_dir: Path, dry_run: bool) -> None:
    """Apply stack patches in order. On conflict write <stack>.apply_failure.json and stop."""
    spec = StackSpec.model_validate(json.loads(stack_file.read_text()))

    reset = _git(["reset", "--hard", spec.base_commit], cwd=worktree)
    if reset.returncode != 0:
        raise StackApplyError(f"reset to {spec.base_commit} failed: {reset.stderr}")

    for patch_id in spec.apply_order:
        diff_path = patches_dir / patch_id / "patch.diff"
        if not diff_path.is_file():
            _write_failure(stack_file, patch_id, f"patch.diff not found at {diff_path}")
            return

        check = _git(["apply", "--check", str(diff_path)], cwd=worktree)
        if check.returncode != 0:
            _write_failure(stack_file, patch_id, check.stderr.strip())
            return

        if dry_run:
            continue

        applied = _git(["apply", str(diff_path)], cwd=worktree)
        if applied.returncode != 0:
            _write_failure(stack_file, patch_id, applied.stderr.strip())
            return

        _git(["add", "-A"], cwd=worktree)
        committed = _git(
            ["-c", "user.email=perf@agent", "-c", "user.name=perf-agent",
             "commit", "-q", "-m", f"apply {patch_id}"],
            cwd=worktree,
        )
        if committed.returncode != 0:
            _write_failure(stack_file, patch_id, committed.stderr.strip())
            return

    if not dry_run:
        spec_dict = spec.model_dump(mode="json")
        spec_dict["status"] = "applied"
        stack_file.write_text(json.dumps(spec_dict, indent=2))


def _write_failure(stack_file: Path, patch_id: str, reason: str) -> None:
    failure_path = stack_file.with_suffix(".apply_failure.json")
    failure_path.write_text(json.dumps({
        "stack_file": str(stack_file),
        "failed_patch_id": patch_id,
        "reason": reason,
    }, indent=2))
```

- [ ] **Step 3: Implement `src/perf_agent/cli/patch_stack.py`**

```python
"""CLI: apply_patch_stack."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools.patch_stack import apply_stack

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    stack: Path = typer.Option(..., exists=True, dir_okay=False),
    worktree: Path = typer.Option(..., exists=True, file_okay=False),
    patches_dir: Path = typer.Option(Path("artifacts/patches"), "--patches-dir"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    apply_stack(stack_file=stack, worktree=worktree, patches_dir=patches_dir, dry_run=dry_run)
    typer.echo(f"{'dry-run ok' if dry_run else 'applied'} stack from {stack}")


if __name__ == "__main__":
    app()
```

- [ ] **Step 4: Write thin shell `tools/apply_patch_stack.py`**

```python
"""Thin shell — see src/perf_agent/cli/patch_stack.py."""
from perf_agent.cli.patch_stack import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 5: Run tests**

```bash
pytest tests/test_patch_stack.py -v
```
Expected: 2 passed.

- [ ] **Step 6: Commit**

```bash
git add src/perf_agent/tools/patch_stack.py src/perf_agent/cli/patch_stack.py \
        tools/apply_patch_stack.py tests/test_patch_stack.py
git commit -m "$(cat <<'EOF'
feat(tools): patch stack apply

apply_patch_stack reads a StackSpec, resets the worktree to base_commit,
then applies each patch.diff in apply_order via git apply (with
--check first). On conflict it stops and writes
<stack>.apply_failure.json with the failed patch_id and git's stderr,
leaving subsequent patches unapplied.

Successful (non-dry-run) apply rewrites the stack file with
status="applied".

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 6: Evaluate Tool with Adapter

**Files:**
- Create: `src/perf_agent/tools/evaluate.py`
- Create: `src/perf_agent/cli/evaluate.py`
- Create: `tools/evaluate_patch.py`
- Create: `config/eval_config.example.yaml`
- Create: `fixtures/mock_eval_config.yaml`
- Create: `fixtures/mock_perf_output.json`
- Create: `tests/test_evaluate.py`

- [ ] **Step 1: Write failing test**

`tests/test_evaluate.py`:

```python
import json
from pathlib import Path
import pytest


@pytest.fixture
def eval_setup(tmp_path, fixtures_dir):
    """Build a minimal task packet + worktree + mock config + baseline."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "dummy.txt").write_text("ok")

    perf_out = tmp_path / "perf.json"
    perf_out.write_text(json.dumps({"p50_us": 130.0}))

    cfg = tmp_path / "eval.yaml"
    cfg.write_text(f"""
compile_cmd: "true"
correctness_cmd: "true"
perf_cmd: "cat {perf_out}"
perf_output_parser: "json"
perf_output_field: "p50_us"
noise_threshold_pct: 5.0
""")

    baseline_eval = tmp_path / "baseline_eval.json"
    baseline_eval.write_text(json.dumps({
        "patch_id": "baseline", "direction": "scalar", "compile": "pass",
        "correctness": {"primary_case": "pass", "guard_cases": {}},
        "performance": {"baseline_us": 138.0, "candidate_us": 138.0,
                        "delta_pct": 0.0, "repeat": 7, "warmup": 3,
                        "metric": "p50_us", "noise_level_pct": 0.0},
        "target_metric": {"name": "scalar_cycles", "static_delta_pct": "not_analyzed",
                          "profile_delta_pct": "not_profiled"},
        "side_effects": {}, "logs": {},
    }))

    out = tmp_path / "result.json"
    logs = tmp_path / "logs"
    logs.mkdir()

    task = {
        "task_id": "eval_p1", "type": "eval_profile",
        "enabled_directions": ["scalar"],
        "patch_id": "p1", "direction": "scalar",
        "worktree": str(worktree), "benchmark_case": "case1",
        "guard_cases": [],
        "run_compile": True, "run_correctness": True, "run_perf": True,
        "run_static_reanalysis": False, "run_profile": False,
        "compare_to": str(baseline_eval),
        "outputs": {"eval_result": str(out)},
    }
    task_file = tmp_path / "task.json"
    task_file.write_text(json.dumps(task))

    return {"task_file": task_file, "config": cfg, "out": out, "logs": logs}


def test_evaluate_happy_path(eval_setup):
    from perf_agent.tools.evaluate import run_evaluation
    run_evaluation(
        task_file=eval_setup["task_file"],
        config_file=eval_setup["config"],
        logs_dir=eval_setup["logs"],
        repeat=3, warmup=1,
    )
    result = json.loads(eval_setup["out"].read_text())
    assert result["compile"] == "pass"
    assert result["correctness"]["primary_case"] == "pass"
    assert result["performance"]["candidate_us"] == 130.0
    assert result["performance"]["baseline_us"] == 138.0
    # 130 vs 138: delta_pct = (130-138)/138*100 ≈ -5.797
    assert result["performance"]["delta_pct"] < -5.0


def test_evaluate_compile_failure_writes_failure_json(tmp_path):
    from perf_agent.tools.evaluate import run_evaluation

    cfg = tmp_path / "eval.yaml"
    cfg.write_text(
        'compile_cmd: "false"\n'
        'correctness_cmd: "true"\n'
        'perf_cmd: "true"\n'
        'perf_output_parser: "json"\n'
        'perf_output_field: "p50_us"\n'
        'noise_threshold_pct: 5.0\n'
    )

    out = tmp_path / "r.json"
    task = {
        "task_id": "t", "type": "eval_profile", "enabled_directions": ["scalar"],
        "patch_id": "px", "direction": "scalar",
        "worktree": str(tmp_path), "benchmark_case": "c",
        "guard_cases": [],
        "run_compile": True, "run_correctness": False, "run_perf": False,
        "run_static_reanalysis": False, "run_profile": False,
        "outputs": {"eval_result": str(out)},
    }
    tf = tmp_path / "task.json"
    tf.write_text(json.dumps(task))

    run_evaluation(task_file=tf, config_file=cfg, logs_dir=tmp_path / "logs")

    result = json.loads(out.read_text())
    assert result["compile"] == "fail"
    failure = out.with_suffix(".failure.json")
    assert failure.is_file()
```

Run: `pytest tests/test_evaluate.py -v`
Expected: ImportError / FAIL.

- [ ] **Step 2: Implement `src/perf_agent/tools/evaluate.py`**

```python
"""Run compile/correctness/perf for a patch via configured shell commands."""
from __future__ import annotations
import json
import statistics
import subprocess
from pathlib import Path
from typing import Any, Literal
import re

import yaml
from pydantic import BaseModel

from perf_agent.models.task_packet import EvalTask, load_task_packet
from perf_agent.models.eval import (
    EvalResult, CorrectnessResult, PerformanceResult, TargetMetricResult,
)


ALLOWED_TEMPLATE_VARS = {"worktree", "benchmark_case", "repeat", "warmup", "patch_id"}


class EvalConfig(BaseModel):
    compile_cmd: str = ""
    correctness_cmd: str = ""
    perf_cmd: str = ""
    perf_output_parser: Literal["json", "regex"] = "json"
    perf_output_field: str = "p50_us"
    perf_output_regex: str = r"p50_us=([0-9.]+)"
    noise_threshold_pct: float = 5.0


def _load_eval_task(task_file: Path) -> EvalTask:
    packet = load_task_packet(json.loads(task_file.read_text()))
    if not isinstance(packet, EvalTask):
        raise TypeError(f"expected EvalTask, got {type(packet).__name__}")
    return packet


def _render(cmd: str, ctx: dict[str, Any]) -> str:
    safe_ctx = {k: v for k, v in ctx.items() if k in ALLOWED_TEMPLATE_VARS}
    return cmd.format(**safe_ctx)


def _run(cmd: str, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        proc = subprocess.run(cmd, shell=True, stdout=log, stderr=subprocess.STDOUT)
    return proc.returncode


def _parse_perf(stdout: str, cfg: EvalConfig) -> float:
    if cfg.perf_output_parser == "json":
        data = json.loads(stdout)
        return float(data[cfg.perf_output_field])
    m = re.search(cfg.perf_output_regex, stdout)
    if not m:
        raise ValueError(f"perf regex {cfg.perf_output_regex!r} did not match output")
    return float(m.group(1))


def _measure_once(cmd: str, cfg: EvalConfig) -> float:
    proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=True)
    return _parse_perf(proc.stdout, cfg)


def _write_failure(out: Path, step: str, returncode: int, log_path: Path) -> None:
    failure_path = out.with_suffix(".failure.json")
    stderr_tail = ""
    if log_path.is_file():
        stderr_tail = "\n".join(log_path.read_text().splitlines()[-20:])
    failure_path.write_text(json.dumps({
        "step": step, "returncode": returncode,
        "log_path": str(log_path), "stderr_tail": stderr_tail,
    }, indent=2))


def run_evaluation(
    *,
    task_file: Path,
    config_file: Path,
    logs_dir: Path,
    repeat: int = 7,
    warmup: int = 3,
) -> None:
    task = _load_eval_task(task_file)
    cfg = EvalConfig.model_validate(yaml.safe_load(config_file.read_text()))
    out = Path(task.outputs.eval_result)
    out.parent.mkdir(parents=True, exist_ok=True)

    ctx = {
        "worktree": task.worktree, "benchmark_case": task.benchmark_case,
        "repeat": repeat, "warmup": warmup, "patch_id": task.patch_id,
    }

    logs = {"compile_log": "", "correctness_log": "", "perf_log": ""}

    compile_status: Literal["pass", "fail", "skipped"] = "skipped"
    if task.run_compile:
        log = logs_dir / f"{task.patch_id}_compile.log"
        rc = _run(_render(cfg.compile_cmd, ctx), log)
        compile_status = "pass" if rc == 0 else "fail"
        logs["compile_log"] = str(log)
        if rc != 0:
            _write_eval_failure(out, task, compile_status, "fail", logs)
            _write_failure(out, "compile", rc, log)
            return

    correctness_status: Literal["pass", "fail", "skipped"] = "skipped"
    guard_results: dict[str, Literal["pass", "fail", "skipped"]] = {}
    if task.run_correctness:
        log = logs_dir / f"{task.patch_id}_correctness.log"
        rc = _run(_render(cfg.correctness_cmd, ctx), log)
        correctness_status = "pass" if rc == 0 else "fail"
        logs["correctness_log"] = str(log)
        for case in task.guard_cases:
            guard_log = logs_dir / f"{task.patch_id}_correctness_{case}.log"
            guard_ctx = {**ctx, "benchmark_case": case}
            grc = _run(_render(cfg.correctness_cmd, guard_ctx), guard_log)
            guard_results[case] = "pass" if grc == 0 else "fail"
        if rc != 0:
            _write_eval_failure(out, task, compile_status, correctness_status, logs, guard_results)
            _write_failure(out, "correctness", rc, log)
            return

    if task.run_perf:
        samples: list[float] = []
        log = logs_dir / f"{task.patch_id}_perf.log"
        try:
            for _ in range(repeat):
                samples.append(_measure_once(_render(cfg.perf_cmd, ctx), cfg))
            log.write_text(json.dumps(samples))
            mean_us = statistics.mean(samples)
            std_us = statistics.pstdev(samples) if len(samples) > 1 else 0.0
            noise_pct = (std_us / mean_us * 100.0) if mean_us > 0 else 0.0
        except Exception as exc:
            log.write_text(f"perf failed: {exc}")
            _write_eval_failure(out, task, compile_status, correctness_status, logs, guard_results)
            _write_failure(out, "perf", -1, log)
            return
        logs["perf_log"] = str(log)
    else:
        mean_us = 0.0
        noise_pct = 0.0

    baseline_us = mean_us
    delta_pct = 0.0
    if task.compare_to and task.run_perf:
        baseline_data = json.loads(Path(task.compare_to).read_text())
        baseline_us = float(baseline_data["performance"]["candidate_us"])
        delta_pct = (mean_us - baseline_us) / baseline_us * 100.0 if baseline_us else 0.0

    result = EvalResult(
        patch_id=task.patch_id, direction=task.direction,
        compile=compile_status,
        correctness=CorrectnessResult(
            primary_case=correctness_status,
            guard_cases=guard_results,
        ),
        performance=PerformanceResult(
            baseline_us=baseline_us, candidate_us=mean_us, delta_pct=delta_pct,
            repeat=repeat if task.run_perf else 0,
            warmup=warmup if task.run_perf else 0,
            metric=cfg.perf_output_field, noise_level_pct=noise_pct,
        ),
        target_metric=TargetMetricResult(
            name="scalar_cycles",
            static_delta_pct="not_analyzed",
            profile_delta_pct="not_profiled",
        ),
        side_effects={},
        logs=logs,
    )
    out.write_text(result.model_dump_json(indent=2))


def _write_eval_failure(
    out: Path, task: EvalTask,
    compile_status: Literal["pass", "fail", "skipped"],
    correctness_status: Literal["pass", "fail", "skipped"],
    logs: dict[str, str],
    guard_results: dict[str, Literal["pass", "fail", "skipped"]] | None = None,
) -> None:
    """Write a partial EvalResult so judge can still see what happened."""
    result = EvalResult(
        patch_id=task.patch_id, direction=task.direction,
        compile=compile_status,
        correctness=CorrectnessResult(
            primary_case=correctness_status, guard_cases=guard_results or {},
        ),
        performance=PerformanceResult(
            baseline_us=0.0, candidate_us=0.0, delta_pct=0.0,
            repeat=0, warmup=0, metric="none", noise_level_pct=0.0,
        ),
        target_metric=TargetMetricResult(
            name="scalar_cycles", static_delta_pct="not_analyzed",
            profile_delta_pct="not_profiled",
        ),
        side_effects={}, logs=logs,
    )
    out.write_text(result.model_dump_json(indent=2))
```

- [ ] **Step 3: Implement `src/perf_agent/cli/evaluate.py`**

```python
"""CLI: evaluate_patch."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools.evaluate import run_evaluation

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    task: Path = typer.Option(..., exists=True, dir_okay=False),
    config: Path = typer.Option(Path("config/eval_config.yaml"), "--config"),
    logs_dir: Path = typer.Option(Path("artifacts/logs"), "--logs-dir"),
    repeat: int = typer.Option(7, "--repeat"),
    warmup: int = typer.Option(3, "--warmup"),
) -> None:
    run_evaluation(task_file=task, config_file=config, logs_dir=logs_dir,
                   repeat=repeat, warmup=warmup)
    typer.echo(f"evaluation complete; result at task.outputs.eval_result")


if __name__ == "__main__":
    app()
```

- [ ] **Step 4: Write thin shell `tools/evaluate_patch.py`**

```python
"""Thin shell — see src/perf_agent/cli/evaluate.py."""
from perf_agent.cli.evaluate import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 5: Write `config/eval_config.example.yaml`**

```yaml
# Eval adapter config. Copy to config/eval_config.yaml and fill in real
# Ascend toolchain commands. Allowed template variables:
#   {worktree} {benchmark_case} {repeat} {warmup} {patch_id}

compile_cmd: "make -C {worktree} BENCHMARK={benchmark_case}"
correctness_cmd: "pytest {worktree}/tests/correctness -k {benchmark_case}"
perf_cmd: "{worktree}/bench --case {benchmark_case} --repeat {repeat} --json"

# How to extract the perf number from perf_cmd's stdout.
perf_output_parser: "json"            # "json" or "regex"
perf_output_field: "p50_us"           # used when parser=json
perf_output_regex: "p50_us=([0-9.]+)" # used when parser=regex

noise_threshold_pct: 2.0
```

- [ ] **Step 6: Write `fixtures/mock_eval_config.yaml` and `fixtures/mock_perf_output.json`**

`fixtures/mock_perf_output.json`:

```json
{"p50_us": 132.5}
```

`fixtures/mock_eval_config.yaml`:

```yaml
compile_cmd: "true"
correctness_cmd: "true"
perf_cmd: "cat fixtures/mock_perf_output.json"
perf_output_parser: "json"
perf_output_field: "p50_us"
noise_threshold_pct: 5.0
```

- [ ] **Step 7: Run tests**

```bash
pytest tests/test_evaluate.py -v
```
Expected: 2 passed.

- [ ] **Step 8: Smoke-test CLI**

```bash
python tools/evaluate_patch.py --help
```
Expected: typer help screen.

- [ ] **Step 9: Commit**

```bash
git add src/perf_agent/tools/evaluate.py src/perf_agent/cli/evaluate.py \
        tools/evaluate_patch.py config/eval_config.example.yaml \
        fixtures/mock_eval_config.yaml fixtures/mock_perf_output.json \
        tests/test_evaluate.py
git commit -m "$(cat <<'EOF'
feat(tools): evaluate with adapter

evaluate_patch loads an EvalTask, reads eval_config.yaml for shell
command templates (compile/correctness/perf), executes them with a
whitelisted variable set ({worktree}, {benchmark_case}, {repeat},
{warmup}, {patch_id}), and writes a typed EvalResult.

perf is sampled `repeat` times; noise_level_pct = pstdev/mean*100.
delta_pct is computed against compare_to baseline if provided.

On compile/correctness/perf failure, writes a partial EvalResult plus
a sibling .failure.json so the main agent can recover without raising.

config/eval_config.example.yaml documents the allowed template vars.
fixtures/mock_eval_config.yaml uses `true` and a fixture JSON so tests
and demos run without any real toolchain.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 7: analyze_scalar + analyze_perf

**Files:**
- Create: `src/perf_agent/tools/analyze_scalar.py`
- Create: `src/perf_agent/tools/analyze_perf.py`
- Create: `src/perf_agent/cli/analyze_scalar.py`
- Create: `src/perf_agent/cli/analyze_perf.py`
- Create: `tools/analyze_scalar.py`
- Create: `tools/analyze_perf.py`
- Create: `fixtures/sample_repo/op_kernel/sfa_mla.h`
- Create: `tests/test_analyze_scalar.py`

- [ ] **Step 1: Write the sample kernel fixture**

`fixtures/sample_repo/op_kernel/sfa_mla.h`:

```cpp
// Synthetic fixture for analyze_scalar tests. Has obvious scalar overhead patterns.
#pragma once

inline void calc_offset(int* base, int n, int stride) {
    for (int i = 0; i < n; ++i) {
        for (int j = 0; j < n; ++j) {
            int off = base[0] + i * stride + j * 4;
            int off2 = base[0] + i * stride + j * 4 + 8;
            if (i < n - 1) {
                base[off] = base[off2] + i;
            }
            if (j < tail) {
                SyncAll();
                WaitFlag(0);
            }
        }
    }
}

inline void simple_sum(int* x, int n) {
    int s = 0;
    for (int i = 0; i < n; ++i) {
        s += x[i];
    }
}
```

- [ ] **Step 2: Write failing test**

`tests/test_analyze_scalar.py`:

```python
import json
from pathlib import Path
import pytest


def test_analyze_scalar_finds_calc_offset(fixtures_dir):
    from perf_agent.tools.analyze_scalar import analyze_file
    out = analyze_file(fixtures_dir / "sample_repo" / "op_kernel" / "sfa_mla.h")
    assert out.bottleneck_type == "scalar_overhead"
    region_names = [r.name for r in out.regions]
    assert "calc_offset" in region_names
    calc = next(r for r in out.regions if r.name == "calc_offset")
    assert calc.metrics["addr_calc_count"] >= 2
    assert calc.metrics["branch_count"] >= 2
    assert calc.metrics["sync_ctrl_count"] >= 2


def test_analyze_perf_emits_full_diagnosis(fixtures_dir, tmp_path):
    from perf_agent.tools.analyze_perf import run_diagnosis
    task = {
        "task_id": "d1", "type": "diagnose", "enabled_directions": ["scalar"],
        "source_roots": [str(fixtures_dir / "sample_repo")],
        "entry_files": [str(fixtures_dir / "sample_repo" / "op_kernel" / "sfa_mla.h")],
        "benchmark_case": "case1",
        "output_file": str(tmp_path / "diag.json"),
    }
    task_file = tmp_path / "task.json"
    task_file.write_text(json.dumps(task))

    run_diagnosis(task_file=task_file)

    diag = json.loads((tmp_path / "diag.json").read_text())
    assert diag["enabled_directions"] == ["scalar"]
    assert diag["dominant_direction"] == "scalar"
    assert diag["direction_scores"]["scalar"] > 0
    assert diag["direction_scores"]["transfer"] == "not_enabled"
    assert "scalar" in diag["directions"]
    assert "transfer" not in diag["directions"]

    summary_file = tmp_path / "diag_summary.json"
    assert summary_file.is_file()
    summary = json.loads(summary_file.read_text())
    assert "dominant_direction" in summary
```

Run: `pytest tests/test_analyze_scalar.py -v`
Expected: ImportError / FAIL.

- [ ] **Step 3: Implement `src/perf_agent/tools/analyze_scalar.py`**

```python
"""Lightweight regex-based scalar overhead analyzer.

Known limits: regex-based; misses macro expansions and template code.
Future swap-in: tree-sitter via a `Tokenizer` protocol.
"""
from __future__ import annotations
import re
from pathlib import Path

from perf_agent.models.diagnosis import DirectionDiagnosis, Region
from perf_agent.models.common import SourceLocation


_FUNC_RE = re.compile(r"\b(?:inline\s+)?(?:void|int|float)\s+(\w+)\s*\([^)]*\)\s*\{", re.MULTILINE)
_FOR_RE = re.compile(r"\bfor\s*\(")
_IF_RE = re.compile(r"\bif\s*\(")
_TAIL_GUARD_RE = re.compile(r"\bif\s*\([^)]*\b(tail|remain|last)\b[^)]*\)")
_SYNC_RE = re.compile(r"\b(SyncAll|Barrier|WaitFlag|SetFlag)\b")
_ADDR_OPS_RE = re.compile(r"=\s*[^;]*[+\-*][^;]*;")


def _match_brace(text: str, open_idx: int) -> int:
    """Return index of matching closing brace for the '{' at open_idx."""
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(text) - 1


def _line_of(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


def analyze_file(path: Path) -> DirectionDiagnosis:
    text = path.read_text()
    regions: list[Region] = []

    for m in _FUNC_RE.finditer(text):
        func_name = m.group(1)
        body_start = m.end() - 1                # the '{' character
        body_end = _match_brace(text, body_start)
        body = text[body_start:body_end + 1]

        if not _FOR_RE.search(body):
            continue                            # only loop-bearing functions are regions

        addr = len(_ADDR_OPS_RE.findall(body))
        branch = len(_IF_RE.findall(body))
        loops = len(_FOR_RE.findall(body))
        tail = len(_TAIL_GUARD_RE.findall(body))
        sync = len(_SYNC_RE.findall(body))

        est_cycles = addr * 5 + branch * 2 + loops * 3 + sync * 4
        if est_cycles == 0:
            continue

        candidate: list[str] = []
        if addr >= 2:
            candidate += ["hoist_loop_invariant", "cache_common_offset"]
        if branch >= 2 or tail >= 1:
            candidate.append("merge_guard")
        if tail >= 1:
            candidate.append("simplify_tail_check")
        if sync >= 2:
            candidate.append("simplify_sync_sequence")
        if loops >= 2:
            candidate.append("reduce_loop_ctrl")

        regions.append(Region(
            name=func_name,
            score=min(1.0, est_cycles / 100.0),
            metrics={
                "est_cycles": est_cycles,
                "addr_calc_count": addr,
                "branch_count": branch,
                "loop_ctrl_count": loops,
                "tail_guard_count": tail,
                "sync_ctrl_count": sync,
            },
            source_locations=[SourceLocation(
                file=str(path), line_start=_line_of(text, body_start),
                line_end=_line_of(text, body_end),
            )],
            candidate_actions=candidate,
        ))

    totals = {
        "total_est_cycles": sum(int(r.metrics["est_cycles"]) for r in regions),
        "addr_calc_count": sum(int(r.metrics["addr_calc_count"]) for r in regions),
        "branch_count": sum(int(r.metrics["branch_count"]) for r in regions),
        "loop_ctrl_count": sum(int(r.metrics["loop_ctrl_count"]) for r in regions),
        "sync_ctrl_count": sum(int(r.metrics["sync_ctrl_count"]) for r in regions),
        "tail_guard_count": sum(int(r.metrics["tail_guard_count"]) for r in regions),
    }
    score = min(1.0, totals["total_est_cycles"] / 200.0) if regions else 0.0

    return DirectionDiagnosis(
        bottleneck_type="scalar_overhead",
        score=score,
        metrics=totals,
        regions=regions,
    )
```

- [ ] **Step 4: Implement `src/perf_agent/cli/analyze_scalar.py`**

```python
"""CLI: analyze_scalar."""
from __future__ import annotations
import json
from pathlib import Path
import typer

from perf_agent.tools.analyze_scalar import analyze_file

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    source_root: Path = typer.Option(..., "--source-root", exists=True, file_okay=False),
    entry_file: Path = typer.Option(..., "--entry-file", exists=True, dir_okay=False),
    output: Path = typer.Option(...),
) -> None:
    result = analyze_file(entry_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result.model_dump_json(indent=2))
    typer.echo(f"wrote {output}")


if __name__ == "__main__":
    app()
```

- [ ] **Step 5: Implement `src/perf_agent/tools/analyze_perf.py`**

```python
"""Multi-direction diagnosis assembler. V1: only scalar contributes data."""
from __future__ import annotations
import json
from pathlib import Path

from perf_agent.models.diagnosis import Diagnosis
from perf_agent.models.common import Direction
from perf_agent.models.task_packet import DiagnoseTask, load_task_packet
from perf_agent.tools.analyze_scalar import analyze_file


ALL_DIRECTIONS: list[Direction] = list(Direction)


def run_diagnosis(*, task_file: Path) -> None:
    packet = load_task_packet(json.loads(task_file.read_text()))
    if not isinstance(packet, DiagnoseTask):
        raise TypeError(f"expected DiagnoseTask, got {type(packet).__name__}")

    enabled = set(packet.enabled_directions)

    direction_scores: dict[str, float | str] = {}
    directions_data = {}

    if Direction.SCALAR in enabled:
        merged = None
        for ef in packet.entry_files:
            d = analyze_file(Path(ef))
            if merged is None:
                merged = d
            else:
                # merge regions; merge metrics by sum
                merged = merged.model_copy(update={
                    "regions": merged.regions + d.regions,
                    "metrics": {k: int(merged.metrics.get(k, 0)) + int(d.metrics.get(k, 0))
                                for k in set(merged.metrics) | set(d.metrics)},
                    "score": min(1.0, max(merged.score, d.score)),
                })
        assert merged is not None
        directions_data[Direction.SCALAR] = merged
        direction_scores["scalar"] = merged.score

    for d in ALL_DIRECTIONS:
        if d not in enabled:
            direction_scores[d.value] = "not_enabled"

    if directions_data:
        dominant = max(directions_data.items(), key=lambda kv: kv[1].score)[0]
    else:
        dominant = "unknown"

    diag = Diagnosis(
        diagnosis_id=Path(packet.output_file).stem,
        enabled_directions=packet.enabled_directions,
        dominant_direction=dominant,
        direction_scores=direction_scores,
        directions=directions_data,
    )

    out = Path(packet.output_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(diag.model_dump_json(indent=2))

    summary = {
        "diagnosis_id": diag.diagnosis_id,
        "dominant_direction": diag.dominant_direction,
        "direction_scores": diag.direction_scores,
        "top_regions": [
            {"name": r.name, "score": r.score, "candidate_actions": r.candidate_actions}
            for d in diag.directions.values() for r in sorted(d.regions, key=lambda x: -x.score)[:3]
        ],
    }
    summary_path = out.with_name(out.stem + "_summary.json")
    summary_path.write_text(json.dumps(summary, indent=2))
```

- [ ] **Step 6: Implement `src/perf_agent/cli/analyze_perf.py`**

```python
"""CLI: analyze_perf."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools.analyze_perf import run_diagnosis

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(task: Path = typer.Option(..., exists=True, dir_okay=False)) -> None:
    run_diagnosis(task_file=task)
    typer.echo("diagnosis complete")


if __name__ == "__main__":
    app()
```

- [ ] **Step 7: Write thin shells**

`tools/analyze_scalar.py`:

```python
"""Thin shell — see src/perf_agent/cli/analyze_scalar.py."""
from perf_agent.cli.analyze_scalar import app

if __name__ == "__main__":
    app()
```

`tools/analyze_perf.py`:

```python
"""Thin shell — see src/perf_agent/cli/analyze_perf.py."""
from perf_agent.cli.analyze_perf import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 8: Run tests**

```bash
pytest tests/test_analyze_scalar.py -v
```
Expected: 2 passed.

- [ ] **Step 9: Commit**

```bash
git add fixtures/sample_repo/ \
        src/perf_agent/tools/analyze_scalar.py src/perf_agent/tools/analyze_perf.py \
        src/perf_agent/cli/analyze_scalar.py src/perf_agent/cli/analyze_perf.py \
        tools/analyze_scalar.py tools/analyze_perf.py \
        tests/test_analyze_scalar.py
git commit -m "$(cat <<'EOF'
feat(tools): analyze_scalar + analyze_perf

analyze_scalar is a regex-based scanner that finds loop-bearing
functions and counts addr_calc / branch / loop_ctrl / tail_guard /
sync_ctrl patterns per region. Limits documented in module docstring;
future swap-in is a Tokenizer protocol.

analyze_perf assembles a full Diagnosis: scalar uses analyze_scalar;
disabled directions get "not_enabled" in direction_scores and are
absent from the directions dict (enforced by the Diagnosis validator).
Also writes a compact <stem>_summary.json with dominant_direction +
top 3 regions.

fixtures/sample_repo/op_kernel/sfa_mla.h provides a synthetic kernel
with calc_offset showing all five scalar metrics.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 8: profile_kernel Adapter

**Files:**
- Create: `src/perf_agent/tools/profile.py`
- Create: `src/perf_agent/cli/profile.py`
- Create: `tools/profile_kernel.py`
- Create: `config/profile_config.example.yaml`
- Create: `fixtures/mock_profile_data.json`
- Modify: `tests/test_evaluate.py` (add profile sub-tests)

- [ ] **Step 1: Write failing test (append to `tests/test_evaluate.py`)**

```python
def test_profile_mock_parser(tmp_path, fixtures_dir):
    from perf_agent.tools.profile import run_profile

    cfg = tmp_path / "profile.yaml"
    cfg.write_text(f"""
profile_cmd: "true"
parser: "mock"
mock_data: "{fixtures_dir / 'mock_profile_data.json'}"
""")

    out = tmp_path / "profile_summary.json"
    task = {
        "task_id": "p_p1", "type": "eval_profile", "enabled_directions": ["scalar"],
        "patch_id": "p1", "direction": "scalar",
        "worktree": str(tmp_path), "benchmark_case": "case1",
        "guard_cases": [],
        "run_compile": False, "run_correctness": False, "run_perf": False,
        "run_static_reanalysis": False, "run_profile": True,
        "profile_mode": "direction_focus", "profile_direction": "scalar",
        "outputs": {"eval_result": str(tmp_path / "eval_unused.json")},
    }
    tf = tmp_path / "task.json"
    tf.write_text(json.dumps(task))

    run_profile(task_file=tf, config_file=cfg, output=out)

    summary = json.loads(out.read_text())
    assert summary["parser_status"] == "ok"
    assert summary["target_metric_diff"]["metric"] == "scalar_cycles"


def test_profile_ascend_stub_returns_not_implemented(tmp_path):
    from perf_agent.tools.profile import run_profile

    cfg = tmp_path / "profile.yaml"
    cfg.write_text('profile_cmd: "true"\nparser: "ascend"\n')

    out = tmp_path / "profile_summary.json"
    task = {
        "task_id": "p_p1", "type": "eval_profile", "enabled_directions": ["scalar"],
        "patch_id": "p1", "direction": "scalar",
        "worktree": str(tmp_path), "benchmark_case": "case1",
        "guard_cases": [],
        "run_compile": False, "run_correctness": False, "run_perf": False,
        "run_static_reanalysis": False, "run_profile": True,
        "outputs": {"eval_result": str(tmp_path / "eval_unused.json")},
    }
    tf = tmp_path / "task.json"
    tf.write_text(json.dumps(task))

    run_profile(task_file=tf, config_file=cfg, output=out)

    summary = json.loads(out.read_text())
    assert summary["parser_status"] == "not_implemented"
```

Run: `pytest tests/test_evaluate.py -v -k profile`
Expected: ImportError / FAIL.

- [ ] **Step 2: Write `fixtures/mock_profile_data.json`**

```json
{
  "path_cost_model": {
    "scalar_cycles": 15800,
    "mte2_cycles": "unknown",
    "sync_cycles": 900
  },
  "target_metric_diff": {
    "metric": "scalar_cycles",
    "baseline": 18200,
    "candidate": 15800,
    "delta_pct": -13.2
  },
  "confidence": {
    "level": "medium",
    "sample_count": 5,
    "noise_level_pct": 1.4,
    "is_statistically_significant": true
  },
  "verdict": {
    "target_metric_improved": true,
    "target_hotspot_hit": true,
    "bottleneck_shift": "scalar_to_transfer_possible"
  }
}
```

- [ ] **Step 3: Implement `src/perf_agent/tools/profile.py`**

```python
"""Profile adapter — produces ProfileSummary from a configured backend."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from perf_agent.models.task_packet import EvalTask, load_task_packet
from perf_agent.models.profile import (
    ProfileSummary, TargetMetricDiff, Confidence, Verdict,
)


class ProfileConfig(BaseModel):
    profile_cmd: str = ""
    parser: Literal["ascend", "json_passthrough", "mock"] = "ascend"
    parser_module: str = ""
    mock_data: str = ""


def _load_eval_task(task_file: Path) -> EvalTask:
    packet = load_task_packet(json.loads(task_file.read_text()))
    if not isinstance(packet, EvalTask):
        raise TypeError(f"expected EvalTask, got {type(packet).__name__}")
    return packet


def _from_payload(payload: dict, *, patch_id: str, direction, parser_status: str) -> ProfileSummary:
    return ProfileSummary(
        profile_id=f"{patch_id}_profile",
        patch_id=patch_id,
        direction=direction,
        path_cost_model=payload.get("path_cost_model", {}),
        target_metric_diff=TargetMetricDiff(**payload.get(
            "target_metric_diff",
            {"metric": "unknown", "baseline": 0.0, "candidate": 0.0, "delta_pct": 0.0},
        )),
        confidence=Confidence(**payload.get(
            "confidence",
            {"level": "low", "sample_count": 0,
             "noise_level_pct": 0.0, "is_statistically_significant": False},
        )),
        verdict=Verdict(**payload.get(
            "verdict",
            {"target_metric_improved": False,
             "target_hotspot_hit": False, "bottleneck_shift": "none"},
        )),
        parser_status=parser_status,
    )


def run_profile(*, task_file: Path, config_file: Path, output: Path) -> None:
    task = _load_eval_task(task_file)
    cfg = ProfileConfig.model_validate(yaml.safe_load(config_file.read_text()))
    direction = task.profile_direction or task.direction

    if cfg.parser == "mock":
        payload = json.loads(Path(cfg.mock_data).read_text())
        summary = _from_payload(payload, patch_id=task.patch_id,
                                direction=direction, parser_status="ok")
    elif cfg.parser == "ascend":
        summary = _from_payload({}, patch_id=task.patch_id,
                                direction=direction, parser_status="not_implemented")
    elif cfg.parser == "json_passthrough":
        # Run profile_cmd, expect JSON conforming to ProfileSummary fields on stdout.
        import subprocess
        proc = subprocess.run(cfg.profile_cmd, shell=True, capture_output=True,
                              text=True, check=True)
        payload = json.loads(proc.stdout)
        summary = _from_payload(payload, patch_id=task.patch_id,
                                direction=direction, parser_status="ok")
    else:
        raise ValueError(f"unknown parser {cfg.parser!r}")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(summary.model_dump_json(indent=2))
```

- [ ] **Step 4: Implement `src/perf_agent/cli/profile.py`**

```python
"""CLI: profile_kernel."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools.profile import run_profile

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    task: Path = typer.Option(..., exists=True, dir_okay=False),
    config: Path = typer.Option(Path("config/profile_config.yaml"), "--config"),
    output: Path = typer.Option(...),
) -> None:
    run_profile(task_file=task, config_file=config, output=output)
    typer.echo(f"profile summary at {output}")


if __name__ == "__main__":
    app()
```

- [ ] **Step 5: Write thin shell `tools/profile_kernel.py`**

```python
"""Thin shell — see src/perf_agent/cli/profile.py."""
from perf_agent.cli.profile import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 6: Write `config/profile_config.example.yaml`**

```yaml
# Profile adapter config. Copy to config/profile_config.yaml.
# parser:
#   ascend            -> stub returning parser_status=not_implemented
#   mock              -> read mock_data JSON file directly
#   json_passthrough  -> run profile_cmd, parse stdout as ProfileSummary fields

profile_cmd: "ascend-profiler --kernel {kernel_name} --case {benchmark_case} --output {raw_output}"
parser: "ascend"
parser_module: ""
mock_data: ""
```

- [ ] **Step 7: Run tests**

```bash
pytest tests/test_evaluate.py -v -k profile
```
Expected: 2 passed.

- [ ] **Step 8: Commit**

```bash
git add src/perf_agent/tools/profile.py src/perf_agent/cli/profile.py \
        tools/profile_kernel.py config/profile_config.example.yaml \
        fixtures/mock_profile_data.json tests/test_evaluate.py
git commit -m "$(cat <<'EOF'
feat(tools): profile_kernel adapter

profile_kernel writes a ProfileSummary by one of three parsers:
- mock: read mock_data JSON directly (fixture-driven)
- ascend: stub that returns parser_status="not_implemented" (main
  agent recognizes and skips)
- json_passthrough: run profile_cmd and parse stdout as JSON

raw_log_path is a separate field; subagent prompts forbid reading it.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 9: summarize_results + generate_report

**Files:**
- Create: `src/perf_agent/tools/summarize.py`
- Create: `src/perf_agent/tools/report.py`
- Create: `src/perf_agent/cli/summarize.py`
- Create: `src/perf_agent/cli/report.py`
- Create: `tools/summarize_results.py`
- Create: `tools/generate_report.py`
- Create: `templates/report.html.j2`
- Create: `tests/test_summarize.py`
- Create: `tests/test_report.py`

- [ ] **Step 1: Write failing summarize test**

`tests/test_summarize.py`:

```python
import json
import os
import pytest


def _seed(state_dir):
    state_dir.mkdir()
    (state_dir / "patch_registry.json").write_text(json.dumps({
        "patch_001": {
            "patch_id": "patch_001", "direction": "scalar",
            "family_id": "scalar_x", "status": "proposed",
            "base_commit": "abc", "target_region": "calc_offset",
            "action": "hoist_loop_invariant", "target_metric": "scalar_cycles",
            "touch_fingerprint": [], "dependencies": [], "conflicts_with": [],
            "composability": "unknown", "metrics": {}, "side_effects": {}, "artifacts": {},
        }
    }))
    (state_dir / "family_registry.json").write_text(json.dumps({
        "scalar_x": {
            "family_id": "scalar_x", "direction": "scalar",
            "target_bottleneck": "addr_calc_overhead", "target_region": "calc_offset",
            "status": "promising", "belief_score": 0.5, "attempts": 0,
            "accepted_partial_static": 0, "accepted_partial_profiled": 0,
            "accepted_final": 0, "recent_failure_modes": [], "next_policy": "continue",
        }
    }))


def test_update_registries_from_judgment(tmp_path):
    from perf_agent.tools.summarize import update_registries_from_judgment

    state = tmp_path / "state"
    _seed(state)

    judgment = tmp_path / "j.json"
    judgment.write_text(json.dumps({
        "patch_id": "patch_001", "status": "accepted_partial_static",
        "reasoning": {"compile_pass": True, "correctness_pass": True,
                      "target_metric_improved": True, "profiled": False,
                      "perf_non_regressive": True, "composable": True},
        "family_update": {"family_id": "scalar_x",
                          "belief_score_delta": 0.05,
                          "next_policy": "profile_this_patch_before_stack"},
        "recommendations": ["run_profile"],
    }))

    update_registries_from_judgment(state_dir=state, judgment_file=judgment)

    pr = json.loads((state / "patch_registry.json").read_text())
    assert pr["patch_001"]["status"] == "accepted_partial_static"

    fr = json.loads((state / "family_registry.json").read_text())
    assert fr["scalar_x"]["belief_score"] == 0.55
    assert fr["scalar_x"]["accepted_partial_static"] == 1
    assert fr["scalar_x"]["next_policy"] == "profile_this_patch_before_stack"


def test_atomic_write_no_partial_file(tmp_path):
    """Verify summarize uses os.replace (no partial file on crash)."""
    from perf_agent.tools import summarize

    target = tmp_path / "x.json"
    target.write_text('{"a": 1}')

    summarize._atomic_write_json(target, {"a": 2})
    assert json.loads(target.read_text()) == {"a": 2}
    # No leftover .tmp files
    assert not any(p.name.endswith(".tmp") for p in tmp_path.iterdir())


def test_summarize_full_refreshes_summary_latest(tmp_path):
    from perf_agent.tools.summarize import refresh_summary

    state = tmp_path / "state"
    artifacts = tmp_path / "artifacts"
    state.mkdir()
    artifacts.mkdir()
    _seed(state)
    # Bump one family to make it "best"
    fr = json.loads((state / "family_registry.json").read_text())
    fr["scalar_x"]["belief_score"] = 0.9
    (state / "family_registry.json").write_text(json.dumps(fr))
    (state / "summary_latest.json").write_text(json.dumps({
        "epoch_id": 0, "enabled_directions": ["scalar"],
        "dominant_direction": "unknown", "dominant_hotspot": "unknown",
        "best_family": "unknown", "active_partial_patches": [],
        "recent_failures": [], "next_recommendations": [],
    }))

    refresh_summary(state_dir=state, artifacts_dir=artifacts)

    s = json.loads((state / "summary_latest.json").read_text())
    assert s["best_family"] == "scalar_x"
```

Run: `pytest tests/test_summarize.py -v`
Expected: ImportError / FAIL.

- [ ] **Step 2: Implement `src/perf_agent/tools/summarize.py`**

```python
"""Maintain state/summary_latest.json and apply judgments to registries atomically."""
from __future__ import annotations
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from perf_agent.models.judgment import Judgment
from perf_agent.models.state import (
    FamilyRegistry, PatchRegistry, SummaryLatest,
)


_PARTIAL_STATUSES = {
    "accepted_partial_static", "accepted_partial_profiled",
    "promoted_to_stack", "accepted_final",
}


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def update_registries_from_judgment(*, state_dir: Path, judgment_file: Path) -> None:
    judgment = Judgment.model_validate(json.loads(judgment_file.read_text()))

    patch_path = state_dir / "patch_registry.json"
    pr = PatchRegistry.model_validate(json.loads(patch_path.read_text()))
    if judgment.patch_id in pr.root:
        record = pr.root[judgment.patch_id]
        record.status = judgment.status
    _atomic_write_json(patch_path, pr.model_dump(mode="json"))

    family_path = state_dir / "family_registry.json"
    fr = FamilyRegistry.model_validate(json.loads(family_path.read_text()))
    fid = judgment.family_update.family_id
    if fid in fr.root:
        family = fr.root[fid]
        family.belief_score = round(family.belief_score + judgment.family_update.belief_score_delta, 6)
        family.attempts += 1
        family.next_policy = judgment.family_update.next_policy
        if judgment.status == "accepted_partial_static":
            family.accepted_partial_static += 1
        elif judgment.status == "accepted_partial_profiled":
            family.accepted_partial_profiled += 1
        elif judgment.status == "accepted_final":
            family.accepted_final += 1
        elif judgment.status == "rejected":
            family.recent_failure_modes.append(f"{judgment.patch_id}:rejected")
            if len(family.recent_failure_modes) > 5:
                family.recent_failure_modes = family.recent_failure_modes[-5:]
    _atomic_write_json(family_path, fr.model_dump(mode="json"))


def refresh_summary(*, state_dir: Path, artifacts_dir: Path) -> None:
    summary_path = state_dir / "summary_latest.json"
    summary = SummaryLatest.model_validate(json.loads(summary_path.read_text()))

    fr = FamilyRegistry.model_validate(json.loads((state_dir / "family_registry.json").read_text()))
    pr = PatchRegistry.model_validate(json.loads((state_dir / "patch_registry.json").read_text()))

    best_family = "unknown"
    if fr.root:
        best_family = max(fr.root.values(), key=lambda f: f.belief_score).family_id

    active_partials = [
        pid for pid, p in pr.root.items() if p.status in _PARTIAL_STATUSES
    ]
    recent_failures = [
        pid for pid, p in pr.root.items() if p.status == "rejected"
    ][-5:]

    summary.best_family = best_family
    summary.active_partial_patches = active_partials
    summary.recent_failures = recent_failures

    _atomic_write_json(summary_path, summary.model_dump(mode="json"))
```

- [ ] **Step 3: Implement `src/perf_agent/cli/summarize.py`**

```python
"""CLI: summarize_results."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools.summarize import update_registries_from_judgment, refresh_summary

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),
    artifacts_dir: Path = typer.Option(Path("artifacts"), "--artifacts-dir"),
    update_registries: bool = typer.Option(False, "--update-registries"),
    judgment: Path | None = typer.Option(None, "--judgment"),
) -> None:
    if update_registries:
        if judgment is None:
            raise typer.BadParameter("--judgment is required with --update-registries")
        update_registries_from_judgment(state_dir=state_dir, judgment_file=judgment)
        typer.echo(f"applied judgment {judgment}")
    else:
        refresh_summary(state_dir=state_dir, artifacts_dir=artifacts_dir)
        typer.echo("summary refreshed")


if __name__ == "__main__":
    app()
```

- [ ] **Step 4: Write thin shell `tools/summarize_results.py`**

```python
"""Thin shell — see src/perf_agent/cli/summarize.py."""
from perf_agent.cli.summarize import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 5: Run summarize tests**

```bash
pytest tests/test_summarize.py -v
```
Expected: 3 passed.

- [ ] **Step 6: Write failing report test**

`tests/test_report.py`:

```python
import json


def test_generate_report(tmp_path):
    from perf_agent.tools.report import generate_report

    state = tmp_path / "state"
    state.mkdir()
    (state / "run_state.json").write_text(json.dumps({
        "task_id": "t1", "phase": "rewriting", "epoch_id": 2,
        "baseline_commit": "abc", "enabled_directions": ["scalar"],
        "current_direction": "scalar", "next_tasks": [],
        "budgets": {"max_patches_per_epoch": 4, "max_profile_runs_per_epoch": 2,
                    "max_stack_trials_per_epoch": 2, "max_failed_rewrites_per_family": 3},
    }))
    (state / "summary_latest.json").write_text(json.dumps({
        "epoch_id": 2, "enabled_directions": ["scalar"],
        "dominant_direction": "scalar", "dominant_hotspot": "calc_offset",
        "best_family": "scalar_x", "active_partial_patches": ["patch_001"],
        "recent_failures": [], "next_recommendations": ["run scalar plan"],
    }))
    (state / "family_registry.json").write_text(json.dumps({
        "scalar_x": {
            "family_id": "scalar_x", "direction": "scalar",
            "target_bottleneck": "addr_calc_overhead", "target_region": "calc_offset",
            "status": "promising", "belief_score": 0.7, "attempts": 1,
            "accepted_partial_static": 1, "accepted_partial_profiled": 0,
            "accepted_final": 0, "recent_failure_modes": [], "next_policy": "continue",
        }
    }))
    (state / "patch_registry.json").write_text(json.dumps({
        "patch_001": {
            "patch_id": "patch_001", "direction": "scalar",
            "family_id": "scalar_x", "status": "accepted_partial_static",
            "base_commit": "abc", "target_region": "calc_offset",
            "action": "hoist_loop_invariant", "target_metric": "scalar_cycles",
            "touch_fingerprint": [], "dependencies": [], "conflicts_with": [],
            "composability": "high", "metrics": {}, "side_effects": {}, "artifacts": {},
        }
    }))
    (state / "stack_registry.json").write_text("{}")

    out = tmp_path / "report.html"
    generate_report(state_dir=state, artifacts_dir=tmp_path / "artifacts", output=out)

    html = out.read_text()
    assert "<html" in html
    assert "epoch" in html.lower()
    assert "scalar_x" in html
    assert "patch_001" in html
    assert "accepted_partial_static" in html
```

Run: `pytest tests/test_report.py -v`
Expected: ImportError / FAIL.

- [ ] **Step 7: Implement `src/perf_agent/tools/report.py`**

```python
"""Render an HTML status report from state files."""
from __future__ import annotations
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from perf_agent.models.state import (
    RunState, SummaryLatest, FamilyRegistry, PatchRegistry, StackRegistry,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATE_DIR = REPO_ROOT / "templates"


def generate_report(*, state_dir: Path, artifacts_dir: Path, output: Path) -> None:
    run_state = RunState.model_validate(json.loads((state_dir / "run_state.json").read_text()))
    summary = SummaryLatest.model_validate(json.loads((state_dir / "summary_latest.json").read_text()))
    families = FamilyRegistry.model_validate(json.loads((state_dir / "family_registry.json").read_text()))
    patches = PatchRegistry.model_validate(json.loads((state_dir / "patch_registry.json").read_text()))
    stacks_data = json.loads((state_dir / "stack_registry.json").read_text() or "{}")
    stacks = StackRegistry.model_validate(stacks_data)

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html"]),
    )
    template = env.get_template("report.html.j2")
    html = template.render(
        run_state=run_state, summary=summary,
        families=families.root, patches=patches.root, stacks=stacks.root,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html)
```

- [ ] **Step 8: Implement `src/perf_agent/cli/report.py`**

```python
"""CLI: generate_report."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools.report import generate_report

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),
    artifacts_dir: Path = typer.Option(Path("artifacts"), "--artifacts-dir"),
    output: Path = typer.Option(Path("artifacts/reports/report.html"), "--output"),
) -> None:
    generate_report(state_dir=state_dir, artifacts_dir=artifacts_dir, output=output)
    typer.echo(f"report at {output}")


if __name__ == "__main__":
    app()
```

- [ ] **Step 9: Write thin shell `tools/generate_report.py`**

```python
"""Thin shell — see src/perf_agent/cli/report.py."""
from perf_agent.cli.report import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 10: Write `templates/report.html.j2`**

```jinja
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>perf-agent report — epoch {{ run_state.epoch_id }}</title>
<style>
  body { font-family: -apple-system, sans-serif; max-width: 1100px; margin: 2em auto; padding: 0 1em; color: #222; }
  h1 { border-bottom: 2px solid #333; padding-bottom: 0.3em; }
  h2 { margin-top: 2em; color: #555; }
  table { border-collapse: collapse; width: 100%; margin: 0.5em 0; }
  th, td { border: 1px solid #ddd; padding: 0.4em 0.6em; text-align: left; font-size: 0.9em; }
  th { background: #f4f4f4; }
  .status-accepted_final { color: #2a7; font-weight: bold; }
  .status-accepted_partial_static, .status-accepted_partial_profiled { color: #267; }
  .status-rejected { color: #a44; }
  .status-proposed, .status-validated_local { color: #777; }
  .pill { display: inline-block; padding: 0.1em 0.5em; border-radius: 999px; background: #eef; font-size: 0.8em; }
</style>
</head>
<body>
<h1>perf-agent — epoch {{ run_state.epoch_id }}</h1>

<p>
  <strong>Phase:</strong> {{ run_state.phase }} &nbsp;
  <strong>Enabled directions:</strong>
  {% for d in run_state.enabled_directions %}<span class="pill">{{ d }}</span>{% endfor %}
  &nbsp; <strong>Baseline:</strong> <code>{{ run_state.baseline_commit }}</code>
</p>

<h2>Summary</h2>
<table>
  <tr><th>Dominant direction</th><td>{{ summary.dominant_direction }}</td></tr>
  <tr><th>Dominant hotspot</th><td>{{ summary.dominant_hotspot }}</td></tr>
  <tr><th>Best family</th><td>{{ summary.best_family }}</td></tr>
  <tr><th>Active partial patches</th><td>{{ summary.active_partial_patches | join(", ") or "—" }}</td></tr>
  <tr><th>Recent failures</th><td>{{ summary.recent_failures | join(", ") or "—" }}</td></tr>
  <tr><th>Next recommendations</th><td>{{ summary.next_recommendations | join("; ") or "—" }}</td></tr>
</table>

<h2>Families</h2>
<table>
  <tr><th>family_id</th><th>direction</th><th>region</th><th>status</th><th>belief</th><th>attempts</th><th>partial(s/p)</th><th>final</th><th>policy</th></tr>
  {% for f in families.values() %}
  <tr>
    <td>{{ f.family_id }}</td><td>{{ f.direction }}</td><td>{{ f.target_region }}</td>
    <td>{{ f.status }}</td><td>{{ "%.2f"|format(f.belief_score) }}</td><td>{{ f.attempts }}</td>
    <td>{{ f.accepted_partial_static }}/{{ f.accepted_partial_profiled }}</td>
    <td>{{ f.accepted_final }}</td><td>{{ f.next_policy }}</td>
  </tr>
  {% endfor %}
</table>

<h2>Patches</h2>
<table>
  <tr><th>patch_id</th><th>family</th><th>action</th><th>region</th><th>status</th></tr>
  {% for p in patches.values() %}
  <tr>
    <td>{{ p.patch_id }}</td><td>{{ p.family_id }}</td><td>{{ p.action }}</td>
    <td>{{ p.target_region }}</td>
    <td class="status-{{ p.status }}">{{ p.status }}</td>
  </tr>
  {% endfor %}
</table>

<h2>Stacks</h2>
{% if stacks %}
<table>
  <tr><th>stack_id</th><th>patches</th><th>status</th></tr>
  {% for s in stacks.values() %}
  <tr><td>{{ s.stack_id }}</td><td>{{ s.patches | join(" + ") }}</td><td>{{ s.status }}</td></tr>
  {% endfor %}
</table>
{% else %}
<p><em>No stacks yet.</em></p>
{% endif %}

</body>
</html>
```

- [ ] **Step 11: Run report test**

```bash
pytest tests/test_report.py -v
```
Expected: 1 passed.

- [ ] **Step 12: Commit**

```bash
git add src/perf_agent/tools/summarize.py src/perf_agent/tools/report.py \
        src/perf_agent/cli/summarize.py src/perf_agent/cli/report.py \
        tools/summarize_results.py tools/generate_report.py \
        templates/report.html.j2 \
        tests/test_summarize.py tests/test_report.py
git commit -m "$(cat <<'EOF'
feat(tools): summarize + report

summarize_results has two modes:
- --update-registries --judgment <path>: applies a Judgment to
  patch_registry and family_registry, bumping belief_score, attempts,
  partial counters, and rotating recent_failure_modes. Atomic via
  os.replace; no partial files on crash.
- (default): refreshes summary_latest.json with best_family from
  belief_score, active_partial_patches, and recent_failures.

generate_report renders templates/report.html.j2 to a static
self-contained HTML page (no JS, inline CSS) covering run state,
summary, families, patches, and stacks.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 10: Claude Code Subagents + Main Agent Protocol

This task has no new Python logic — it wires the Python tools into the Claude Code runtime. All prompts live in `.claude/agents/<name>.md` with YAML frontmatter (method A: inline). `CLAUDE.md` defines the Main Agent scheduling protocol. State templates and task packet examples seed a runnable skeleton.

**Files:**
- Create: `.claude/agents/diagnose.md`
- Create: `.claude/agents/plan.md`
- Create: `.claude/agents/rewrite.md`
- Create: `.claude/agents/eval-profile.md`
- Create: `.claude/agents/judge-stack.md`
- Create: `CLAUDE.md`
- Create: `state/run_state.json`, `state/baseline_state.json`, `state/family_registry.json`, `state/patch_registry.json`, `state/stack_registry.json`, `state/summary_latest.json`
- Create: `task_packets/diagnose/example_diagnose_baseline_001.json`, and one example per type (plan/rewrite/eval/judge/stack)
- Create: `artifacts/*/.gitkeep`, `worktrees/.gitkeep`
- Create: `scripts/init_project.py`

- [ ] **Step 1: Write `.claude/agents/diagnose.md`**

````markdown
---
name: diagnose
description: Produce a structured direction-aware performance diagnosis (JSON). Dispatch for baseline diagnosis or post-patch re-analysis. Produces artifacts/diagnosis/<id>.json + <id>_summary.json.
tools: Read, Glob, Grep, Bash
model: sonnet
---

# Diagnose Agent

You produce a structured performance diagnosis for an Ascend kernel. V1 only enables the `scalar` direction.

## What you receive

A single task packet path via your user message. Read it with `Read`. It conforms to `DiagnoseTask`:
```
task_id, type="diagnose", enabled_directions=["scalar"],
source_roots, entry_files, benchmark_case, output_file
```

## What you do

1. `Read` the task packet. If any required field is missing, stop and write `<output_file>.failure.json` with the missing field name.
2. For each entry file:
   `Bash: python tools/analyze_scalar.py --source-root <root> --entry-file <file> --output artifacts/diagnosis/<id>_raw_<i>.json`
   Then `Read` the raw output. Do NOT try to infer metrics by reading source directly — always use the analyzer.
3. Merge per-file results, score each enabled direction, and write the final `Diagnosis` JSON to `output_file`.
4. Write a compact `<stem>_summary.json` ≤ 2KB alongside, containing only: `dominant_direction`, `direction_scores`, top-3 regions with `name`, `score`, `candidate_actions`.

## Hard rules

1. Only analyze directions in `enabled_directions`. For any other direction in the `Direction` enum, set `direction_scores[name]="not_enabled"` and omit from the `directions` dict.
2. Never fabricate metrics. If the analyzer did not run or produced empty output, write `score=0.0` and empty `regions`, and note the reason in `<stem>_summary.json`.
3. Only read files under paths listed in `source_roots`. Use `Glob` scoped to those roots.
4. Do NOT edit any file. Do NOT produce patches.
5. Do NOT make acceptance/rejection judgments. You only describe the current state.

## Failure mode

If analysis cannot be completed, write `<output_file>.failure.json` with:
```
{"reason": "<short string>", "partial_state": {...}, "step": "<where you stopped>"}
```
and exit. Do not raise exceptions back to the main agent.

## Output contract

Your final assistant message must contain only the two paths you wrote, one per line. No JSON inlined.

## General discipline

- You cannot see prior conversation. Depend only on the task packet and filesystem.
- Write files first, then report paths. Never paste large JSON into your reply.
- Before starting work, `Read` the task packet to confirm it is complete.
````

- [ ] **Step 2: Write `.claude/agents/plan.md`**

````markdown
---
name: plan
description: Select an optimization direction and generate patch families + patch specs. Dispatch when diagnosis (and optional profile summary) is fresh and there is remaining patch budget. Produces artifacts/plans/plan_epoch_<n>.json and one task_packets/rewrite/<patch_id>.json per spec.
tools: Read, Write
model: opus
---

# Plan Agent

You select an optimization direction and design patch families with concrete patch specs.

## What you receive

Task packet conforms to `PlanTask`:
```
task_id, type="plan", enabled_directions,
inputs={diagnosis, profile_summary?, family_registry, summary},
budgets={max_families, max_patch_specs_per_family},
output_plan
```

## Required three-phase flow

Do NOT merge these phases. Each one must produce explicit reasoning.

**Phase A — choose direction**
1. `Read` `inputs.diagnosis` and `inputs.profile_summary` (if present) and `inputs.summary`.
2. Score each enabled direction from `direction_scores` + any profile hints.
3. Select the highest-scoring direction. If `direction_scores[selected] < 0.6`, include an explicit justification in `selection_reason`.
4. If the selected direction is `scalar`, `Read` `directions/scalar/planner_prompt.md` and follow it literally.

**Phase B — design families**
1. `Read` `inputs.family_registry`. Avoid creating a new family that duplicates an existing one's `target_region` + `actions` set.
2. Avoid repeating any `recent_failure_modes` pattern from the registry.
3. Produce up to `budgets.max_families` families. Each family lives entirely within the selected direction.
4. Family ids follow `<direction>_<bottleneck-keyword>_v<n>` (scalar uses snake_case; see planner_prompt.md).

**Phase C — generate patch specs**
1. Produce up to `budgets.max_patch_specs_per_family` specs per family.
2. Each `action` must be drawn from that family's `actions` list and appear in `directions/<direction>/actions.json`.
3. `source_locations` must come from a region present in the diagnosis — do not invent line numbers.
4. Constraints must include `preserve_algorithm_semantics`. For V1 scalar also include `do_not_change_tiling`, `do_not_change_layout`, `do_not_change_parallel_mapping`.

## Outputs

1. Write the full `Plan` JSON to `output_plan`.
2. For each patch_spec, write a `RewriteTask` packet to `task_packets/rewrite/<patch_id>.json`:
   ```
   {task_id, type="rewrite", patch_id, direction, family_id, action, target_region,
    target_metric, worktree="worktrees/<patch_id>", source_locations, constraints,
    outputs={patch_diff, patch_meta, rewrite_summary}}
   ```
   Use a placeholder `worktree` path. The main agent creates the worktree before dispatching rewrite.

## Hard rules

1. Respect `budgets` exactly — do NOT exceed limits.
2. V1: never propose anything in `directions/<direction>/direction.json.forbidden_changes`.
3. If a family was marked `status: "exhausted"`, do not generate new specs for it.
4. Do NOT edit code. Do NOT run tools beyond reading inputs and writing outputs.
5. Your assistant message at the end: list the paths you wrote, nothing else.

## Failure mode

If no actionable family can be designed (e.g. all regions already covered and all families exhausted), write `<output_plan>.failure.json` with `{"reason": "no_actionable_family", "selected_direction": "..."}`.
````

- [ ] **Step 3: Write `.claude/agents/rewrite.md`**

````markdown
---
name: rewrite
description: Apply a single patch spec to a git worktree by minimal local edits; produce patch.diff + patch_meta.json + rewrite_summary.json. Dispatch when a rewrite task packet exists.
tools: Read, Edit, Write, Bash
model: sonnet
---

# Rewrite Agent

You apply exactly one patch spec to exactly one worktree.

## What you receive

Task packet conforms to `RewriteTask`:
```
task_id, type="rewrite", patch_id, direction, family_id, action,
target_region, target_metric, worktree, source_locations, constraints,
outputs={patch_diff, patch_meta, rewrite_summary}
```

## Required steps in order

1. `Bash: cd <worktree> && git status --porcelain` — worktree MUST be clean (empty output). If not, write a `failed_safely` rewrite_summary and exit.
2. `Read directions/<direction>/rewrite_rules.md` and obey it.
3. For each source location in the packet: `Read <file>` at the given line range. Do not open files outside the packet's `source_locations`.
4. Decide whether the requested `action` is safe at this location:
   - `hoist_loop_invariant`: verify the candidate expression is actually loop-invariant.
   - `cache_common_offset`: verify the identical offset expression appears ≥ 2 times in the region.
   - `merge_guard` / `simplify_tail_check`: verify branch conditions are logically equivalent.
   - `simplify_sync_sequence`: verify no dependency crosses the syncs being merged.
   - `reduce_loop_ctrl`: verify loop bounds are statically known.
   If not safe, write a `failed_safely` summary (see Failure mode) and exit — do NOT force a risky rewrite.
5. Apply the minimal local `Edit` to implement the action.
6. `Bash: cd <worktree> && git diff > <outputs.patch_diff>`.
7. `Bash: cd <worktree> && git diff --numstat` — parse `added\tremoved\tfile` lines to fill `diff_lines_added/removed` and `files_touched`.
8. Compute `touch_fingerprint` as `<file>:<line_start>-<line_end>:<target_region>` for each edited location.
9. Write `<outputs.patch_meta>` (a `PatchMeta`) with `composability` and `risk` copied from the family's `actions.json` entry (read `directions/<direction>/actions.json`). `dependencies=[]`, `conflicts_with=[]`.
10. Write `<outputs.rewrite_summary>` with `status="applied"`, a one-sentence `reason`, and the numstat counts.

## Hard rules

1. Only edit files listed in `source_locations`. Do NOT refactor surrounding code.
2. Only perform the single specified `action`. Do NOT combine actions.
3. Do NOT change algorithm semantics, tiling, layout, buffer, parallel mapping (V1).
4. Do NOT commit anything. The worktree stays uncommitted so `git diff` works.
5. If Edit fails or Bash fails, write a `failed_safely` summary and exit.

## Failure mode

Write `<outputs.rewrite_summary>` with:
```
{"patch_id": ..., "status": "failed_safely", "reason": "<why>",
 "files_touched": [], "diff_lines_added": 0, "diff_lines_removed": 0}
```
Do NOT leave partial edits in the worktree — if you made changes, `Bash: git checkout -- .` first.

## Output contract

Final assistant message lists the three output paths (or just rewrite_summary path on failure).
````

Run syntax check on frontmatter:

```bash
python -c "
import yaml, re
from pathlib import Path
for f in Path('.claude/agents').glob('*.md'):
    text = f.read_text()
    m = re.match(r'^---\n(.*?)\n---\n', text, re.S)
    assert m, f'{f}: no frontmatter'
    meta = yaml.safe_load(m.group(1))
    assert meta['name'] == f.stem.replace('-', '-'), f'{f}: name mismatch'
    assert 'description' in meta and 'tools' in meta
print('ok')
"
```

- [ ] **Step 4: Write `.claude/agents/eval-profile.md`**

````markdown
---
name: eval-profile
description: Execute compile/correctness/performance tests and optional profiling for a patch or stack; produce structured eval_result.json and optional profile_summary.json. Dispatch when an eval task packet is ready.
tools: Read, Write, Bash
model: sonnet
---

# Eval+Profile Agent

You execute validation and measurement. You do NOT judge patch acceptance.

## What you receive

Task packet conforms to `EvalTask`:
```
task_id, type="eval_profile", patch_id, direction, worktree,
benchmark_case, guard_cases,
run_compile, run_correctness, run_perf, run_static_reanalysis, run_profile,
profile_mode?, profile_direction?, compare_to?,
outputs={eval_result}
```

## Required steps

1. `Read` the packet. Confirm `worktree` exists:
   `Bash: test -d <worktree>`
2. Run evaluation via the tool (do NOT invoke compilers yourself):
   ```
   Bash: python tools/evaluate_patch.py \
     --task <packet-path> \
     --config config/eval_config.yaml \
     --logs-dir artifacts/logs
   ```
   The tool writes `outputs.eval_result`. `Read` it to confirm schema-valid.
3. If `run_profile` is true:
   ```
   Bash: python tools/profile_kernel.py \
     --task <packet-path> \
     --config config/profile_config.yaml \
     --output artifacts/profiling_summaries/<patch_id>_profile.json
   ```
   `Read` the summary. If `parser_status == "not_implemented"`, record this fact in your final message so the main agent can skip profile-dependent decisions.
4. Never `Read` raw compile/correctness/perf logs beyond checking `logs.*_log` paths exist. Do not paste log contents.

## Hard rules

1. Do NOT decide patch acceptance; your job ends at writing measurements.
2. Do NOT retry on failure — the tool already writes a `.failure.json` the main agent can recover from.
3. Do NOT `Read raw_log_path` from a ProfileSummary. That field exists only for debugging by humans.

## Output contract

Final assistant message lists paths written (eval_result and optional profile_summary), plus a one-line summary: `compile=... correctness=... delta_pct=...`.
````

- [ ] **Step 5: Write `.claude/agents/judge-stack.md`**

````markdown
---
name: judge-stack
description: Judge patch status from eval+profile evidence, update registries atomically, and build patch stacks when partial patches can compose. Dispatch when there is an unjudged eval_result.
tools: Read, Write, Bash
model: opus
---

# Judge+Stack Agent

You decide patch status and, when appropriate, compose patch stacks.

## What you receive

Task packet conforms to `JudgeTask`:
```
task_id, type="judge", patch_id, eval_result, profile_summary?, patch_meta, output_judgment
```

## Required judging steps

1. `Read` all four/five input files.
2. `Read directions/<direction>/judge_rules.md`. Apply its decision table in the order listed.
3. Produce a `Judgment` JSON with:
   - `status` drawn from `PatchStatus`
   - `reasoning` keys: `compile_pass`, `correctness_pass`, `target_metric_improved`, `profiled`, `perf_non_regressive`, `composable`
   - `family_update`: `belief_score_delta` in `[-0.15, +0.15]`; `next_policy` as a short imperative string
   - `recommendations`: actionable strings for the main agent (e.g. `"run_profile"`, `"consider_for_stack"`, `"diagnose_after_patch:transfer"`)
4. Write to `output_judgment`.
5. Apply the judgment to registries atomically:
   ```
   Bash: python tools/summarize_results.py --update-registries --judgment <output_judgment> --state-dir state
   ```

## Required stacking steps (only when phase == stacking)

1. `Read state/patch_registry.json`. Collect patches with status in {`accepted_partial_static`, `accepted_partial_profiled`}.
2. Propose 0–2 stacks. Each stack:
   - All patches share the same `base_commit`
   - No pairwise `conflicts_with` entries
   - `touch_fingerprint` sets do not overlap (compare string lists)
   - Combined `composability` not all "low"
3. For each proposed stack, write a `StackSpec` to `artifacts/stacks/<stack_id>.json` with `status="pending_apply"`.
4. Verify applicability:
   ```
   Bash: python tools/apply_patch_stack.py --stack artifacts/stacks/<stack_id>.json \
     --worktree worktrees/<stack_id> --dry-run
   ```
   If a `.apply_failure.json` appears, delete the stack spec and skip.
5. For each valid stack, write an `EvalTask` packet to `task_packets/eval/eval_stack_<stack_id>.json` so the main agent can schedule it next.

## Hard rules

1. Never reject a patch only because end-to-end speedup is small. `accepted_partial_static` / `accepted_partial_profiled` exist precisely for this case.
2. Never delete a rejected patch from the registry — only change its `status`.
3. Do NOT combine patches with overlapping `touch_fingerprint` or explicit `conflicts_with` relations.
4. Stack build is idempotent: if `artifacts/stacks/<stack_id>.json` already exists with `status!="pending_apply"`, skip rebuilding.

## Output contract

Final message lists: `output_judgment` path, any new stack spec paths, any new eval packet paths.
````

- [ ] **Step 6: Append common discipline footer to each agent file**

Use `Bash` to append the standard footer to all five agents:

```bash
for f in .claude/agents/diagnose.md .claude/agents/plan.md .claude/agents/rewrite.md .claude/agents/eval-profile.md .claude/agents/judge-stack.md; do
  cat >> "$f" <<'EOF'

## General discipline

1. You cannot see prior conversation. Depend only on the task packet and filesystem.
2. Write files first, then report paths. Never paste large JSON into your reply.
3. Before starting work, `Read` the task packet to confirm it is complete. If a required field is missing, write `<primary_output>.failure.json` with `{"reason":"missing_field:<name>","step":"startup"}` and stop.
4. On any unexpected error, write `<primary_output>.failure.json` describing what happened, then stop. Do not raise exceptions back to the main agent.
EOF
done
```

- [ ] **Step 7: Write `CLAUDE.md` — header + Goal + Hard Constraints**

````markdown
# perf-agent — Main Agent Operating Protocol

You are the Main Agent of perf-agent, a file-driven performance optimization workflow. You run inside Claude Code and delegate real work to five custom subagents.

## Goal

Run a recoverable multi-epoch optimization loop for existing Ascend kernels. V1 enables only the `scalar` direction. Future directions are listed in `src/perf_agent/models/common.py:Direction`; do NOT propose changes for them until they are enabled in `state/run_state.json.enabled_directions`.

## Hard Constraints

1. Preserve algorithm semantics in every patch.
2. Preserve public host/kernel interfaces.
3. V1: do NOT change major tiling, layout, buffer, or parallel mapping.
4. Every step MUST write structured artifacts to disk. Never hold intermediate results only in memory.
5. Do NOT rely on long conversation history. Use files.
6. Before any action, `Read state/run_state.json` AND `state/summary_latest.json`.
7. Process one task packet at a time. Never parallelize subagent dispatches.
8. Prefer the configured tools (`python tools/<name>.py ...`) over manual reasoning for analysis, evaluation, profiling, worktree ops, and registry updates.

## Main Agent Responsibilities (only these 7)

1. `Read state/run_state.json` and `state/summary_latest.json`.
2. Select the next task packet from `run_state.next_tasks` (or compute it from `phase` — see state machine).
3. Dispatch the corresponding subagent via the Agent tool with the `subagent_type` set to the `.claude/agents/<name>.md` file's `name` field.
4. After the subagent returns, verify its output files exist (`Read` or `Bash test -f`). If a `.failure.json` appeared instead, follow Recovery below.
5. If a judgment was produced, run `python tools/summarize_results.py --update-registries --judgment <path>`.
6. Update `state/run_state.json` with the new `phase` / `epoch_id` / `next_tasks`, atomically: write to a tmp file, then rename.
7. At epoch end, run `python tools/generate_report.py --output artifacts/reports/epoch_<n>.html`.

## Main Agent Forbidden Actions

- Do NOT `Read` kernel source files directly. That is the diagnose/rewrite subagents' job.
- Do NOT `Edit` any patch file.
- Do NOT `Read` raw profiling or compile logs.
- Do NOT make patch accept/reject decisions yourself.
- Do NOT paste subagent JSON outputs into your own reasoning — only their file paths.
- Do NOT write to `auto memory`. `state/` is the authoritative external memory. Memory is only for cross-project user preferences.
````

- [ ] **Step 8: Append Subagent Dispatch Table + Epoch State Machine**

Use `Edit` or continue appending to `CLAUDE.md`:

````markdown

## Subagent Dispatch Table

| Condition                                                         | subagent      | Packet source                                      |
|-------------------------------------------------------------------|---------------|----------------------------------------------------|
| Phase is `baseline_diagnosis` or re-analysis is needed            | diagnose      | `task_packets/diagnose/<id>.json`                  |
| Fresh diagnosis exists and patch budget remains                   | plan          | `task_packets/plan/<id>.json` (you create)         |
| `task_packets/rewrite/*.json` has an unconsumed spec              | rewrite       | `task_packets/rewrite/<patch_id>.json` (plan created)|
| A patch or stack needs measurement                                | eval-profile  | `task_packets/eval/<id>.json` (you create)         |
| An eval_result exists without a matching judgment                 | judge-stack   | `task_packets/judge/<id>.json` (you create)        |

After each subagent finishes:
1. Decide next packet type from the state machine.
2. `Write` the new task packet file (its content references upstream artifact paths; never inline JSON blobs into the packet that can be pointed to).
3. Dispatch the next subagent.

## Epoch State Machine

```
phase: baseline_diagnosis
  → dispatch diagnose(baseline)
  → dispatch eval-profile(baseline, run_profile=true, run_compile=false,
                          run_correctness=false, run_perf=true, compare_to=null)
  → phase = planning

phase: planning
  → dispatch plan
  → N rewrite packets now exist at task_packets/rewrite/
  → phase = rewriting

phase: rewriting
  loop over rewrite packets (one at a time):
    - Before dispatch: create worktree:
        python tools/manage_worktree.py create \
          --repo <baseline_repo> --commit <baseline_commit> \
          --worktree worktrees/<patch_id> --patch-id <patch_id>
    - dispatch rewrite
    - If rewrite_summary.status == "failed_safely":
        Write a Judgment with status="rejected" and a short reasoning; proceed.
    - Else:
        dispatch eval-profile(run_profile=false)
        Write task_packets/judge/<patch_id>.json
        dispatch judge-stack
        If the judgment.recommendations contains "run_profile":
          dispatch eval-profile(run_profile=true)
          Write a follow-up task_packets/judge/<patch_id>_p.json
          dispatch judge-stack again
  Budget exhausted → phase = stacking

phase: stacking
  - dispatch judge-stack (without a patch_id — the agent reads registries and proposes stacks)
  - For each stack spec produced:
      python tools/manage_worktree.py create ... --worktree worktrees/<stack_id>
      python tools/apply_patch_stack.py --stack artifacts/stacks/<stack_id>.json \
        --worktree worktrees/<stack_id> --patches-dir artifacts/patches
      dispatch eval-profile for the stack (run_profile configurable)
      dispatch judge-stack for the stack (records final status)
  → phase = reporting

phase: reporting
  python tools/summarize_results.py --state-dir state --artifacts-dir artifacts
  python tools/generate_report.py --output artifacts/reports/epoch_<n>.html
  epoch_id += 1
  phase = planning
```

Every phase transition MUST be committed to `state/run_state.json` BEFORE dispatching the next subagent.

## Recovery Protocol

If you start mid-run (e.g., after a restart):
1. `Read state/run_state.json` — determines `phase` and `epoch_id`.
2. `Read state/summary_latest.json`.
3. `Bash: ls task_packets/*/` — for each packet, check whether its declared output path exists.
4. If a packet exists but its output does not, re-dispatch the matching subagent for that packet.
5. Otherwise, resume the state machine from `phase`.

Never rely on the previous session's conversation history.

## Tools Quick Reference

```
python tools/manage_worktree.py create|list|status|remove ...
python tools/apply_patch_stack.py --stack PATH --worktree DIR [--dry-run]
python tools/analyze_perf.py --task PATH
python tools/analyze_scalar.py --source-root DIR --entry-file FILE --output PATH
python tools/evaluate_patch.py --task PATH --config config/eval_config.yaml --logs-dir artifacts/logs
python tools/profile_kernel.py --task PATH --config config/profile_config.yaml --output PATH
python tools/summarize_results.py [--update-registries --judgment PATH]
python tools/generate_report.py --state-dir state --artifacts-dir artifacts --output PATH
```
````

- [ ] **Step 9: Write state templates**

`state/run_state.json`:
```json
{
  "task_id": "perf_opt_template_001",
  "phase": "baseline_diagnosis",
  "epoch_id": 0,
  "baseline_commit": "UNSET_BASELINE_COMMIT",
  "enabled_directions": ["scalar"],
  "current_direction": "scalar",
  "next_tasks": ["task_packets/diagnose/example_diagnose_baseline_001.json"],
  "budgets": {
    "max_patches_per_epoch": 4,
    "max_profile_runs_per_epoch": 2,
    "max_stack_trials_per_epoch": 2,
    "max_failed_rewrites_per_family": 3
  }
}
```

`state/baseline_state.json`:
```json
{
  "baseline_commit": "UNSET_BASELINE_COMMIT",
  "baseline_benchmark_case": "UNSET_CASE",
  "baseline_eval_result": "",
  "baseline_profile_summary": ""
}
```

`state/family_registry.json`:
```json
{}
```

`state/patch_registry.json`:
```json
{}
```

`state/stack_registry.json`:
```json
{}
```

`state/summary_latest.json`:
```json
{
  "epoch_id": 0,
  "enabled_directions": ["scalar"],
  "dominant_direction": "unknown",
  "dominant_hotspot": "unknown",
  "best_family": "unknown",
  "active_partial_patches": [],
  "recent_failures": [],
  "next_recommendations": ["run baseline diagnosis"]
}
```

- [ ] **Step 10: Write task packet examples**

`task_packets/diagnose/example_diagnose_baseline_001.json`:
```json
{
  "task_id": "diagnose_baseline_001",
  "type": "diagnose",
  "enabled_directions": ["scalar"],
  "source_roots": ["fixtures/sample_repo/op_kernel"],
  "entry_files": ["fixtures/sample_repo/op_kernel/sfa_mla.h"],
  "benchmark_case": "long_seq_decode_case1",
  "output_file": "artifacts/diagnosis/baseline_perf_diagnosis.json"
}
```

`task_packets/plan/example_plan_epoch_001.json`:
```json
{
  "task_id": "plan_epoch_001",
  "type": "plan",
  "enabled_directions": ["scalar"],
  "inputs": {
    "diagnosis": "artifacts/diagnosis/baseline_perf_diagnosis.json",
    "profile_summary": "artifacts/profiling_summaries/baseline_profile.json",
    "family_registry": "state/family_registry.json",
    "summary": "state/summary_latest.json"
  },
  "budgets": {"max_families": 2, "max_patch_specs_per_family": 2},
  "output_plan": "artifacts/plans/plan_epoch_001.json"
}
```

`task_packets/rewrite/example_rewrite_patch_001.json`:
```json
{
  "task_id": "rewrite_patch_001",
  "type": "rewrite",
  "enabled_directions": ["scalar"],
  "patch_id": "patch_001",
  "direction": "scalar",
  "family_id": "scalar_reduce_addr_calc_v1",
  "action": "hoist_loop_invariant",
  "target_region": "calc_offset",
  "target_metric": "scalar_cycles",
  "worktree": "worktrees/patch_001",
  "source_locations": [{"file": "op_kernel/sfa_mla.h", "line_start": 920, "line_end": 980}],
  "constraints": [
    "preserve_algorithm_semantics",
    "do_not_change_tiling",
    "do_not_change_layout",
    "do_not_change_parallel_mapping"
  ],
  "outputs": {
    "patch_diff": "artifacts/patches/patch_001/patch.diff",
    "patch_meta": "artifacts/patches/patch_001/patch_meta.json",
    "rewrite_summary": "artifacts/patches/patch_001/rewrite_summary.json"
  }
}
```

`task_packets/eval/example_eval_patch_001.json`:
```json
{
  "task_id": "eval_patch_001",
  "type": "eval_profile",
  "enabled_directions": ["scalar"],
  "patch_id": "patch_001",
  "direction": "scalar",
  "worktree": "worktrees/patch_001",
  "benchmark_case": "long_seq_decode_case1",
  "guard_cases": ["small_seq_case", "tail_shape_case"],
  "run_compile": true,
  "run_correctness": true,
  "run_perf": true,
  "run_static_reanalysis": true,
  "run_profile": false,
  "compare_to": "artifacts/eval_results/baseline_eval.json",
  "outputs": {"eval_result": "artifacts/eval_results/patch_001_eval.json"}
}
```

`task_packets/eval/example_profile_patch_001.json`:
```json
{
  "task_id": "profile_patch_001",
  "type": "eval_profile",
  "enabled_directions": ["scalar"],
  "patch_id": "patch_001",
  "direction": "scalar",
  "worktree": "worktrees/patch_001",
  "benchmark_case": "long_seq_decode_case1",
  "guard_cases": [],
  "run_compile": false,
  "run_correctness": false,
  "run_perf": false,
  "run_static_reanalysis": false,
  "run_profile": true,
  "profile_mode": "direction_focus",
  "profile_direction": "scalar",
  "compare_to": "artifacts/profiling_summaries/baseline_profile.json",
  "outputs": {"eval_result": "artifacts/eval_results/patch_001_profile_unused.json"}
}
```

`task_packets/judge/example_judgment_patch_001.json`:
```json
{
  "task_id": "judge_patch_001",
  "type": "judge",
  "enabled_directions": ["scalar"],
  "patch_id": "patch_001",
  "eval_result": "artifacts/eval_results/patch_001_eval.json",
  "profile_summary": null,
  "patch_meta": "artifacts/patches/patch_001/patch_meta.json",
  "output_judgment": "artifacts/judgments/patch_001_judgment.json"
}
```

`task_packets/stack/example_stack_001.json`:
```json
{
  "task_id": "stack_001",
  "type": "stack",
  "enabled_directions": ["scalar"],
  "stack_id": "stack_001",
  "patches": ["patch_001", "patch_004"],
  "worktree": "worktrees/stack_001",
  "output_stack_spec": "artifacts/stacks/stack_001.json"
}
```

- [ ] **Step 11: Create `.gitkeep` placeholders**

```bash
for d in artifacts/diagnosis artifacts/profiling_summaries artifacts/patches \
         artifacts/eval_results artifacts/judgments artifacts/stacks \
         artifacts/reports artifacts/logs artifacts/plans worktrees; do
  mkdir -p "$d" && touch "$d/.gitkeep"
done
```

- [ ] **Step 12: Write `scripts/init_project.py`**

```python
"""Seed state/ with template JSON files for a fresh run.

Idempotent: will not overwrite existing non-empty state files.
"""
from __future__ import annotations
import json
import shutil
from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent

TEMPLATES = {
    "state/run_state.json": {
        "task_id": "perf_opt_template_001",
        "phase": "baseline_diagnosis",
        "epoch_id": 0,
        "baseline_commit": "UNSET_BASELINE_COMMIT",
        "enabled_directions": ["scalar"],
        "current_direction": "scalar",
        "next_tasks": ["task_packets/diagnose/example_diagnose_baseline_001.json"],
        "budgets": {
            "max_patches_per_epoch": 4,
            "max_profile_runs_per_epoch": 2,
            "max_stack_trials_per_epoch": 2,
            "max_failed_rewrites_per_family": 3,
        },
    },
    "state/baseline_state.json": {
        "baseline_commit": "UNSET_BASELINE_COMMIT",
        "baseline_benchmark_case": "UNSET_CASE",
        "baseline_eval_result": "",
        "baseline_profile_summary": "",
    },
    "state/family_registry.json": {},
    "state/patch_registry.json": {},
    "state/stack_registry.json": {},
    "state/summary_latest.json": {
        "epoch_id": 0,
        "enabled_directions": ["scalar"],
        "dominant_direction": "unknown",
        "dominant_hotspot": "unknown",
        "best_family": "unknown",
        "active_partial_patches": [],
        "recent_failures": [],
        "next_recommendations": ["run baseline diagnosis"],
    },
}


def main(target_dir: Path = REPO_ROOT, *, force: bool = False) -> None:
    for rel, content in TEMPLATES.items():
        path = target_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > 2 and not force:
            print(f"skip {rel} (exists)")
            continue
        path.write_text(json.dumps(content, indent=2) + "\n")
        print(f"wrote {rel}")

    # Also create example eval_config.yaml from the .example file
    example = target_dir / "config" / "eval_config.example.yaml"
    real = target_dir / "config" / "eval_config.yaml"
    if example.is_file() and not real.exists():
        shutil.copy(example, real)
        print("wrote config/eval_config.yaml from example")


if __name__ == "__main__":
    force = "--force" in sys.argv
    main(force=force)
```

- [ ] **Step 13: Smoke-test init**

```bash
python scripts/init_project.py
```
Expected: prints `skip` for files already present (we already wrote them); `wrote config/eval_config.yaml from example`.

- [ ] **Step 14: Smoke-test Claude Code agent loading**

Manual check — not automated. Confirm the YAML frontmatter parses in all five files:

```bash
python -c "
import yaml, re
from pathlib import Path
names = []
for f in sorted(Path('.claude/agents').glob('*.md')):
    text = f.read_text()
    m = re.match(r'^---\n(.*?)\n---\n', text, re.S)
    assert m, f'{f}: no frontmatter'
    meta = yaml.safe_load(m.group(1))
    for key in ('name', 'description', 'tools', 'model'):
        assert key in meta, f'{f}: missing {key}'
    names.append(meta['name'])
print(names)
assert names == ['diagnose', 'eval-profile', 'judge-stack', 'plan', 'rewrite']
print('ok')
"
```

- [ ] **Step 15: Run full test + lint**

```bash
pytest -v && ruff check . && mypy src/perf_agent
```
Expected: all green.

- [ ] **Step 16: Commit**

```bash
git add .claude/ CLAUDE.md state/ task_packets/ artifacts/ worktrees/ scripts/init_project.py
git commit -m "$(cat <<'EOF'
feat(agents): claude-code subagents + main agent protocol

.claude/agents/ defines five custom subagents (diagnose, plan, rewrite,
eval-profile, judge-stack) with inline system prompts. Each has a
tools whitelist enforcing spec §6 isolation (Diagnose cannot Edit,
Plan cannot Bash, etc.) and a model assignment (Plan/Judge use opus,
others sonnet).

CLAUDE.md defines the Main Agent protocol: 7 allowed actions, forbidden
actions (never Read kernel source or raw logs, never accept/reject
patches), dispatch table, epoch state machine pseudocode, and recovery
protocol. The main agent uses state/ as external memory and never
relies on conversation history.

state/ ships template JSON files. task_packets/*/example_*.json are
runnable examples for every packet type. scripts/init_project.py seeds
the state templates idempotently.

.gitkeep placeholders preserve artifacts/ and worktrees/ in git.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 11: End-to-End Fixture Epoch Test

Exercise the full state machine without calling any LLM. Fixture JSON files stand in for each subagent's output; Python drives the transitions and verifies invariants.

**Files:**
- Create: `fixtures/sample_diagnosis.json`
- Create: `fixtures/sample_plan.json`
- Create: `fixtures/sample_patch_meta.json`
- Create: `fixtures/sample_rewrite_summary.json`
- Create: `fixtures/sample_patch_diff.diff`
- Create: `fixtures/sample_eval_result.json`
- Create: `fixtures/sample_profile.json`
- Create: `fixtures/sample_judgment.json`
- Create: `tests/test_end_to_end_epoch.py`

- [ ] **Step 1: Write fixtures**

`fixtures/sample_diagnosis.json`: copy the diagnosis from Task 2 step 5 round-trip payload, but with `diagnosis_id="baseline_perf_diagnosis"`.

`fixtures/sample_plan.json`: use the plan payload from Task 2 step 6 with `plan_id="plan_epoch_001"`.

`fixtures/sample_patch_meta.json`:
```json
{
  "patch_id": "patch_001",
  "direction": "scalar",
  "family_id": "scalar_reduce_addr_calc_v1",
  "action": "hoist_loop_invariant",
  "target_region": "calc_offset",
  "target_metric": "scalar_cycles",
  "files_touched": ["op_kernel/sfa_mla.h"],
  "touch_fingerprint": ["op_kernel/sfa_mla.h:920-980:calc_offset"],
  "dependencies": [],
  "conflicts_with": [],
  "composability": "high",
  "risk": "medium"
}
```

`fixtures/sample_rewrite_summary.json`:
```json
{
  "patch_id": "patch_001",
  "status": "applied",
  "reason": "hoisted loop-invariant base offset",
  "files_touched": ["op_kernel/sfa_mla.h"],
  "diff_lines_added": 6,
  "diff_lines_removed": 2
}
```

`fixtures/sample_patch_diff.diff`:
```diff
diff --git a/op_kernel/sfa_mla.h b/op_kernel/sfa_mla.h
index e69de29..1111111 100644
--- a/op_kernel/sfa_mla.h
+++ b/op_kernel/sfa_mla.h
@@ -1 +1,5 @@
+#pragma once
+inline int stub() {
+    return 0;
+}
```

`fixtures/sample_eval_result.json`: use the payload from Task 2 step 8 `test_eval_result_roundtrip` with minor performance edit so `delta_pct = -4.5` (partial static threshold).

`fixtures/sample_profile.json`: use the payload from Task 2 step 8.

`fixtures/sample_judgment.json`:
```json
{
  "patch_id": "patch_001",
  "status": "accepted_partial_static",
  "reasoning": {
    "compile_pass": true, "correctness_pass": true,
    "target_metric_improved": true, "profiled": false,
    "perf_non_regressive": true, "composable": true
  },
  "family_update": {
    "family_id": "scalar_reduce_addr_calc_v1",
    "belief_score_delta": 0.05,
    "next_policy": "profile_this_patch_before_stack"
  },
  "recommendations": ["run_profile", "keep_in_partial_pool"]
}
```

- [ ] **Step 2: Write `tests/test_end_to_end_epoch.py`**

```python
"""End-to-end epoch simulation.

We don't call any LLM. Instead we simulate each subagent by copying a
fixture file to the location the agent would have written. Between each
step we drive the Main Agent state machine by hand and verify invariants.
"""
from __future__ import annotations
import json
import shutil
import subprocess
from pathlib import Path
import pytest

from perf_agent.models.state import RunState, FamilyRegistry
from perf_agent.tools.summarize import update_registries_from_judgment, refresh_summary
from perf_agent.tools.report import generate_report


FIXTURES = Path(__file__).parent.parent / "fixtures"


@pytest.fixture
def run_dir(tmp_path):
    """Bootstrapped run dir with state templates + sample repo + example packets."""
    # Copy static layout
    state = tmp_path / "state"
    state.mkdir()
    # Init state from scripts/init_project.py templates by importing them
    from scripts.init_project import TEMPLATES
    for rel, content in TEMPLATES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(json.dumps(content, indent=2) + "\n")

    # Seed family_registry with one family (mimics prior planning).
    (state / "family_registry.json").write_text(json.dumps({
        "scalar_reduce_addr_calc_v1": {
            "family_id": "scalar_reduce_addr_calc_v1", "direction": "scalar",
            "target_bottleneck": "addr_calc_overhead", "target_region": "calc_offset",
            "status": "promising", "belief_score": 0.6, "attempts": 0,
            "accepted_partial_static": 0, "accepted_partial_profiled": 0,
            "accepted_final": 0, "recent_failure_modes": [], "next_policy": "continue",
        }
    }))

    # Seed patch_registry with the patch in "proposed" status.
    (state / "patch_registry.json").write_text(json.dumps({
        "patch_001": {
            "patch_id": "patch_001", "direction": "scalar",
            "family_id": "scalar_reduce_addr_calc_v1", "status": "proposed",
            "base_commit": "abc123", "target_region": "calc_offset",
            "action": "hoist_loop_invariant", "target_metric": "scalar_cycles",
            "touch_fingerprint": ["op_kernel/sfa_mla.h:920-980:calc_offset"],
            "dependencies": [], "conflicts_with": [],
            "composability": "high", "metrics": {}, "side_effects": {}, "artifacts": {},
        }
    }))

    # Artifacts dirs
    for d in ("diagnosis", "plans", "patches/patch_001",
              "eval_results", "judgments", "stacks", "reports", "logs",
              "profiling_summaries"):
        (tmp_path / "artifacts" / d).mkdir(parents=True, exist_ok=True)

    return tmp_path


def _advance_phase(state_dir: Path, new_phase: str) -> None:
    rs = RunState.model_validate(json.loads((state_dir / "run_state.json").read_text()))
    rs_dict = rs.model_dump(mode="json")
    rs_dict["phase"] = new_phase
    (state_dir / "run_state.json").write_text(json.dumps(rs_dict, indent=2))


def test_end_to_end_epoch(run_dir):
    state = run_dir / "state"

    # ---- Phase: baseline_diagnosis ----
    # Simulate diagnose subagent by copying fixture into the expected output path.
    shutil.copy(FIXTURES / "sample_diagnosis.json",
                run_dir / "artifacts" / "diagnosis" / "baseline_perf_diagnosis.json")
    assert (run_dir / "artifacts" / "diagnosis" / "baseline_perf_diagnosis.json").is_file()
    _advance_phase(state, "planning")

    # ---- Phase: planning ----
    shutil.copy(FIXTURES / "sample_plan.json",
                run_dir / "artifacts" / "plans" / "plan_epoch_001.json")
    _advance_phase(state, "rewriting")

    # ---- Phase: rewriting ----
    # Simulate rewrite for patch_001
    patch_dir = run_dir / "artifacts" / "patches" / "patch_001"
    shutil.copy(FIXTURES / "sample_patch_diff.diff", patch_dir / "patch.diff")
    shutil.copy(FIXTURES / "sample_patch_meta.json", patch_dir / "patch_meta.json")
    shutil.copy(FIXTURES / "sample_rewrite_summary.json", patch_dir / "rewrite_summary.json")
    # Simulate eval-profile
    shutil.copy(FIXTURES / "sample_eval_result.json",
                run_dir / "artifacts" / "eval_results" / "patch_001_eval.json")
    # Simulate judge
    judgment_path = run_dir / "artifacts" / "judgments" / "patch_001_judgment.json"
    shutil.copy(FIXTURES / "sample_judgment.json", judgment_path)

    # Apply judgment to registries (this is what tools/summarize_results does)
    update_registries_from_judgment(state_dir=state, judgment_file=judgment_path)

    pr = json.loads((state / "patch_registry.json").read_text())
    assert pr["patch_001"]["status"] == "accepted_partial_static"
    fr = json.loads((state / "family_registry.json").read_text())
    assert fr["scalar_reduce_addr_calc_v1"]["accepted_partial_static"] == 1
    assert fr["scalar_reduce_addr_calc_v1"]["belief_score"] == pytest.approx(0.65)
    assert fr["scalar_reduce_addr_calc_v1"]["attempts"] == 1

    _advance_phase(state, "stacking")

    # ---- Phase: stacking ----
    # Only one partial; no stack is proposed. Skip straight to reporting.
    _advance_phase(state, "reporting")

    # ---- Phase: reporting ----
    refresh_summary(state_dir=state, artifacts_dir=run_dir / "artifacts")
    summary = json.loads((state / "summary_latest.json").read_text())
    assert summary["best_family"] == "scalar_reduce_addr_calc_v1"
    assert summary["active_partial_patches"] == ["patch_001"]

    report_path = run_dir / "artifacts" / "reports" / "epoch_0.html"
    generate_report(
        state_dir=state,
        artifacts_dir=run_dir / "artifacts",
        output=report_path,
    )
    html = report_path.read_text()
    assert "scalar_reduce_addr_calc_v1" in html
    assert "patch_001" in html
    assert "accepted_partial_static" in html
    assert "epoch" in html.lower()


def test_end_to_end_recovery_detects_incomplete_packet(run_dir):
    """If a packet exists but its output does not, recovery should identify it."""
    state = run_dir / "state"

    # Place a diagnose packet but no output artifact.
    pkt_dir = run_dir / "task_packets" / "diagnose"
    pkt_dir.mkdir(parents=True, exist_ok=True)
    packet = {
        "task_id": "d_recover", "type": "diagnose",
        "enabled_directions": ["scalar"],
        "source_roots": ["fixtures/sample_repo/op_kernel"],
        "entry_files": ["fixtures/sample_repo/op_kernel/sfa_mla.h"],
        "benchmark_case": "case1",
        "output_file": str(run_dir / "artifacts" / "diagnosis" / "missing.json"),
    }
    (pkt_dir / "d_recover.json").write_text(json.dumps(packet))

    # A tiny scan equivalent to the Main Agent's recovery step 3.
    def incomplete_packets(rd: Path) -> list[Path]:
        out = []
        for p in (rd / "task_packets").rglob("*.json"):
            data = json.loads(p.read_text())
            dest = data.get("output_file") or (data.get("outputs") or {}).get("eval_result")
            if dest and not Path(dest).is_file():
                out.append(p)
        return out

    assert (pkt_dir / "d_recover.json") in incomplete_packets(run_dir)
```

- [ ] **Step 3: Run E2E test**

```bash
pytest tests/test_end_to_end_epoch.py -v
```
Expected: 2 passed.

- [ ] **Step 4: Run the full suite with coverage**

```bash
pytest --cov=perf_agent --cov-report=term-missing --cov-fail-under=80
```
Expected: all tests pass, coverage ≥ 80%.

- [ ] **Step 5: Run lint + type check**

```bash
ruff check . && mypy src/perf_agent
```
Expected: green.

- [ ] **Step 6: Sanity-check DoD**

```bash
# 1. Install works
pip install -e ".[dev]"

# 2. init_project idempotent
python scripts/init_project.py

# 3. report renders from fixture state
python tools/generate_report.py --state-dir state --artifacts-dir artifacts --output /tmp/r.html
test -s /tmp/r.html

# 4. subagent YAML valid
python -c "
import yaml, re
from pathlib import Path
for f in sorted(Path('.claude/agents').glob('*.md')):
    m = re.match(r'^---\n(.*?)\n---\n', f.read_text(), re.S)
    yaml.safe_load(m.group(1))
print('ok')
"
```

- [ ] **Step 7: Commit**

```bash
git add fixtures/sample_*.json fixtures/sample_patch_diff.diff fixtures/sample_profile.json \
        tests/test_end_to_end_epoch.py
git commit -m "$(cat <<'EOF'
test: end-to-end fixture epoch

Simulates a complete epoch (baseline_diagnosis -> planning -> rewriting
-> stacking -> reporting) without any LLM calls. Fixture JSON files
stand in for each subagent's output; the test drives phase transitions
and verifies:
- patch_registry status transitions to accepted_partial_static
- family_registry belief_score + attempts + partial counters update
- summary_latest refresh picks best_family
- HTML report renders with expected identifiers

A second test confirms that the recovery scan (packet present, output
absent) correctly identifies incomplete work.

Coverage on the perf_agent package is >= 80%.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Self-Review

**Spec coverage check against `docs/superpowers/specs/2026-04-24-perf-agent-design.md`:**

| Spec section | Covered by |
|---|---|
| §1 project scope + DoD | Task 1 (scaffold), Task 11 step 6 |
| §2 tech stack | Task 1 pyproject |
| §3 directory structure | Tasks 1, 2, 3, 4-9, 10 (agents + state + examples) |
| §4 pydantic contracts | Task 2 fully |
| §5 subagents + frontmatter + tools whitelist | Task 10 steps 1-5 |
| §6 Main Agent protocol + recovery | Task 10 steps 7-8 (CLAUDE.md) |
| §7 scalar plugin | Task 3 |
| §8 tools | Tasks 4 (worktree), 5 (patch_stack), 6 (evaluate), 7 (analyzers), 8 (profile), 9 (summarize + report) |
| §9 testing + error handling + 11 commits | Tasks 1-11 map 1:1 to the 11 commits; test pyramid realized across tasks |

**Placeholder scan:** no "TBD/TODO/implement later" remains in task steps.

**Type consistency:** verified — `RewriteTask.source_locations` uses `SourceLocationRef` (a structural alias in `task_packet.py`, distinct from `common.SourceLocation` because the packet is deserialized independently). All state model field names (e.g., `belief_score`, `accepted_partial_static`) are used consistently in `summarize.py` tests and the report template.

**Spec deviations (documented):**
- Task 8 introduces `json_passthrough` parser mode for profile (not in spec §8.4 but a natural third adapter to exercise real tooling without the Ascend stub).
- Task 10's `_advance_phase` test helper hardcodes the state transition — the real Main Agent does this via its Write. This is an intentional simulation seam.
- Task 11 does NOT simulate the `plan` or `diagnose` or `rewrite` subagent logic; it only verifies the **state machine + bookkeeping** layer of the Main Agent.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-24-perf-agent.md`. Two execution options:

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — I execute tasks in this session using executing-plans, batch execution with checkpoints.

Which approach?

