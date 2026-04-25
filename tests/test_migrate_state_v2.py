"""Test scripts/migrate_state_v2.py one-shot migration."""
import json
from pathlib import Path

from perf_agent.models.state import FamilyRegistry, PatchRegistry, RunState


def _write(p: Path, data: dict):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2))


def test_migrate_state_v2(tmp_path, monkeypatch):
    state_dir = tmp_path / "state"
    _write(state_dir / "family_registry.json", {
        "fam_a": {"family_id": "fam_a", "direction": "scalar",
                  "target_bottleneck": "x", "target_region": "y",
                  "status": "promising", "belief_score": 0.42, "attempts": 1,
                  "accepted_partial_static": 0, "accepted_partial_profiled": 0,
                  "accepted_final": 0, "recent_failure_modes": [], "next_policy": "n"},
    })
    _write(state_dir / "patch_registry.json", {
        "p_a": {"patch_id": "p_a", "direction": "scalar", "family_id": "fam_a",
                "status": "validated_local", "base_commit": "abc", "target_region": "y",
                "action": "x", "target_metric": "m", "touch_fingerprint": [], "dependencies": [],
                "conflicts_with": [], "composability": "high", "metrics": {}, "side_effects": {},
                "artifacts": {}},
    })
    _write(state_dir / "run_state.json", {
        "task_id": "t", "phase": "planning", "epoch_id": 0, "baseline_commit": "abc",
        "enabled_directions": ["scalar"], "current_direction": "scalar", "next_tasks": [],
        "budgets": {"max_patches_per_epoch": 4, "max_profile_runs_per_epoch": 2,
                    "max_stack_trials_per_epoch": 2, "max_failed_rewrites_per_family": 3},
    })

    import subprocess, sys
    res = subprocess.run([sys.executable, "scripts/migrate_state_v2.py",
                          "--state-dir", str(state_dir)],
                         capture_output=True, text=True, check=True)
    assert "migrated" in res.stdout

    fr = FamilyRegistry.model_validate(json.loads((state_dir / "family_registry.json").read_text()))
    assert fr.root["fam_a"].belief_by_parent == {"baseline": 0.42}

    pr = PatchRegistry.model_validate(json.loads((state_dir / "patch_registry.json").read_text()))
    assert pr.root["p_a"].parent_patch_id == "baseline"

    rs = RunState.model_validate(json.loads((state_dir / "run_state.json").read_text()))
    assert rs.budgets.stagnation_K_rewrite == 3
    assert rs.budgets.stagnation_K_perf == 5

    backups = list(state_dir.parent.glob("state.backup_*"))
    assert len(backups) == 1
