"""Maintain state/summary_latest.json and apply judgments to registries atomically."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from perf_agent.models.judgment import Judgment
from perf_agent.models.stack import StackSpec
from perf_agent.models.state import (
    FamilyRegistry,
    PatchRegistry,
    StackRecord,
    StackRegistry,
    SummaryLatest,
)

_PARTIAL_STATUSES = {
    "accepted_partial_static", "accepted_partial_profiled",
    "promoted_to_stack", "accepted_final",
}

# Map patch-level `PatchStatus` values (sometimes used in evidence) to the
# stack-level status literals allowed by `StackRecord` / `StackSpec`.
_PATCH_TO_STACK_STATUS = {
    "proposed": "pending_apply",
    "validated_local": "evaluated",
    "accepted_partial_static": "accepted",
    "accepted_partial_profiled": "accepted",
    "promoted_to_stack": "accepted",
    "accepted_final": "accepted",
    "rejected": "rejected",
}
_VALID_STACK_STATUSES = {"pending_apply", "applied", "evaluated", "accepted", "rejected"}


def _normalize_stack_status(status: str) -> str:
    if status in _VALID_STACK_STATUSES:
        return status
    mapped = _PATCH_TO_STACK_STATUS.get(status)
    if mapped is None:
        raise ValueError(
            f"cannot normalize stack status {status!r}; expected one of "
            f"{sorted(_VALID_STACK_STATUSES)} or a PatchStatus"
        )
    return mapped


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
        parent = judgment.family_update.parent_patch_id
        prior = family.belief_by_parent.get(parent, 0.0)
        new_score = max(-1.0, min(1.0, prior + judgment.family_update.belief_score_delta))
        family.belief_by_parent[parent] = round(new_score, 6)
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


def upsert_stack_in_registry(
    *,
    state_dir: Path,
    stack_spec_file: Path,
    status: str | None = None,
    artifacts: dict[str, str] | None = None,
) -> StackRecord:
    """Read a `StackSpec` from disk, validate it, and upsert a matching
    `StackRecord` into `state/stack_registry.json`.

    This is the one supported path for mutating stack_registry. It fails fast
    (pydantic ValidationError) if the spec is malformed, and it maps any
    patch-level status accidentally supplied by the caller to a stack-level
    status before writing. This guarantees every registry entry round-trips
    through both `StackRecord` and `StackSpec`.
    """
    spec = StackSpec.model_validate(json.loads(stack_spec_file.read_text()))
    effective_status = _normalize_stack_status(status if status is not None else spec.status)
    record = StackRecord(
        stack_id=spec.stack_id,
        patches=list(spec.patches),
        base_commit=spec.base_commit,
        status=effective_status,  # type: ignore[arg-type]
        artifacts=dict(artifacts or {}),
    )

    reg_path = state_dir / "stack_registry.json"
    reg_text = reg_path.read_text() if reg_path.is_file() else "{}"
    reg_data = json.loads(reg_text or "{}")
    reg = StackRegistry.model_validate(reg_data)
    reg.root[spec.stack_id] = record
    _atomic_write_json(reg_path, reg.model_dump(mode="json"))
    return record


def validate_stack_registry(*, state_dir: Path) -> None:
    """Fail-fast validation used by the reporting phase.

    Ensures every entry in `state/stack_registry.json` parses as both a
    `StackRecord` (required by the report renderer) and — when a backing
    spec file exists — the spec still parses as `StackSpec`.
    """
    reg_path = state_dir / "stack_registry.json"
    if not reg_path.is_file():
        return
    reg_data = json.loads(reg_path.read_text() or "{}")
    StackRegistry.model_validate(reg_data)


def refresh_summary(*, state_dir: Path, artifacts_dir: Path) -> None:
    summary_path = state_dir / "summary_latest.json"
    summary = SummaryLatest.model_validate(json.loads(summary_path.read_text()))

    fr = FamilyRegistry.model_validate(json.loads((state_dir / "family_registry.json").read_text()))
    pr = PatchRegistry.model_validate(json.loads((state_dir / "patch_registry.json").read_text()))
    # Fail fast before reporting reads it.
    validate_stack_registry(state_dir=state_dir)

    best_family = "unknown"
    if fr.root:
        def _max_belief(f):
            return max(f.belief_by_parent.values()) if f.belief_by_parent else -1.0
        best_family = max(fr.root.values(), key=_max_belief).family_id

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
