"""Git worktree management."""
from __future__ import annotations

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
