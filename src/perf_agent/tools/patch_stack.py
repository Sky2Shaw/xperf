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
    """Apply stack patches in order. On conflict write <stack>.apply_failure.json and stop.

    In dry_run mode, patches are applied to the worktree to detect sequential conflicts,
    but no commits are made and the worktree is reset to base_commit at the end.
    """
    spec = StackSpec.model_validate(json.loads(stack_file.read_text()))

    reset = _git(["reset", "--hard", spec.base_commit], cwd=worktree)
    if reset.returncode != 0:
        raise StackApplyError(f"reset to {spec.base_commit} failed: {reset.stderr}")

    # Parent-link order validation: parent must apply before child.
    position = {pid: i for i, pid in enumerate(spec.apply_order)}
    for child, parent in spec.parent_links.items():
        if parent == "baseline":
            continue
        if parent not in position:
            _write_failure(stack_file, child,
                           f"parent {parent!r} not in apply_order")
            if dry_run:
                _git(["reset", "--hard", spec.base_commit], cwd=worktree)
            return
        if position[parent] >= position[child]:
            _write_failure(stack_file, child,
                           f"parent {parent!r} must apply before {child!r} "
                           f"(positions {position[parent]} vs {position[child]})")
            if dry_run:
                _git(["reset", "--hard", spec.base_commit], cwd=worktree)
            return

    failed = False
    for patch_id in spec.apply_order:
        diff_path = patches_dir / patch_id / "patch.diff"
        if not diff_path.is_file():
            _write_failure(stack_file, patch_id, f"patch.diff not found at {diff_path}")
            failed = True
            break

        # Skip empty diffs (no-op patches are valid)
        if not diff_path.read_text().strip():
            continue

        check = _git(["apply", "--check", str(diff_path)], cwd=worktree)
        if check.returncode != 0:
            _write_failure(stack_file, patch_id, check.stderr.strip())
            failed = True
            break

        applied = _git(["apply", str(diff_path)], cwd=worktree)
        if applied.returncode != 0:
            _write_failure(stack_file, patch_id, applied.stderr.strip())
            failed = True
            break

        if not dry_run:
            _git(["add", "-A"], cwd=worktree)
            committed = _git(
                ["-c", "user.email=perf@agent", "-c", "user.name=perf-agent",
                 "commit", "-q", "-m", f"apply {patch_id}"],
                cwd=worktree,
            )
            if committed.returncode != 0:
                _write_failure(stack_file, patch_id, committed.stderr.strip())
                failed = True
                break

    if dry_run:
        _git(["reset", "--hard", spec.base_commit], cwd=worktree)
    elif not failed:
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
