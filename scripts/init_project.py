"""Seed state/ with template JSON files for a fresh run.

Idempotent: will not overwrite existing non-empty state files.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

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

    example = target_dir / "config" / "eval_config.example.yaml"
    real = target_dir / "config" / "eval_config.yaml"
    if example.is_file() and not real.exists():
        shutil.copy(example, real)
        print("wrote config/eval_config.yaml from example")


if __name__ == "__main__":
    force = "--force" in sys.argv
    main(force=force)
