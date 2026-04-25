import json
import subprocess
from pathlib import Path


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
    from perf_agent.tools.worktree import create, list_worktrees, remove, status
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
