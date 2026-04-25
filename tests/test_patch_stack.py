import json
import subprocess
from pathlib import Path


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


def test_apply_stack_rejects_inverted_parent_order(tmp_path):
    """If patch B.parent_patch_id == A.patch_id, stack.apply_order must put A first."""
    import os
    from perf_agent.tools.patch_stack import apply_stack

    worktree = tmp_path / "wt"
    worktree.mkdir()
    env = {**os.environ,
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "init", "-q", str(worktree)], check=True, env=env)
    subprocess.run(["git", "-C", str(worktree), "commit", "--allow-empty",
                    "-m", "seed", "-q"], check=True, env=env)
    base = subprocess.run(["git", "-C", str(worktree), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()

    patches_dir = tmp_path / "patches"
    (patches_dir / "p_A").mkdir(parents=True)
    (patches_dir / "p_A" / "patch.diff").write_text("")
    (patches_dir / "p_B").mkdir(parents=True)
    (patches_dir / "p_B" / "patch.diff").write_text("")

    stack = tmp_path / "stack.json"
    stack.write_text(json.dumps({
        "stack_id": "s_bad",
        "base_commit": base,
        "patches": ["p_A", "p_B"],
        "directions": ["scalar"],
        "composition_type": "same_direction",
        "apply_order": ["p_B", "p_A"],
        "selection_reason": ["x"],
        "risk": ["y"],
        "status": "pending_apply",
        "parent_links": {"p_B": "p_A", "p_A": "baseline"},
    }))

    apply_stack(stack_file=stack, worktree=worktree,
                patches_dir=patches_dir, dry_run=True)

    failure = stack.with_suffix(".apply_failure.json")
    assert failure.is_file()
    data = json.loads(failure.read_text())
    assert "parent" in data["reason"].lower()
