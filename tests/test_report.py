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
            "status": "promising", "belief_by_parent": {"baseline": 0.7}, "attempts": 1,
            "accepted_partial_static": 1, "accepted_partial_profiled": 0,
            "accepted_final": 0, "recent_failure_modes": [], "next_policy": "continue",
        }
    }))
    (state / "patch_registry.json").write_text(json.dumps({
        "patch_001": {
            "patch_id": "patch_001", "direction": "scalar",
            "family_id": "scalar_x", "status": "accepted_partial_static",
            "parent_patch_id": "baseline",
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
