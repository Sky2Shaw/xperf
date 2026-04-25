"""End-to-end epoch simulation.

We don't call any LLM. Instead we simulate each subagent by copying a
fixture file to the location the agent would have written. Between each
step we drive the Main Agent state machine by hand and verify invariants.

Covers:
- happy path: accepted_partial_static → best_family + report
- rejected path: compile/correctness failure → registry.status=rejected
  and family.recent_failure_modes updated
- recovery: find_incomplete_packets (production code under
  perf_agent.tools.recovery) identifies packets whose outputs are missing.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from perf_agent.models.state import RunState
from perf_agent.tools.recovery import find_incomplete_packets
from perf_agent.tools.report import generate_report
from perf_agent.tools.summarize import refresh_summary, update_registries_from_judgment

FIXTURES = Path(__file__).parent.parent / "fixtures"


@pytest.fixture
def run_dir(tmp_path):
    """Bootstrapped run dir with state templates + sample repo + example packets."""
    state = tmp_path / "state"
    state.mkdir()

    from scripts.init_project import TEMPLATES
    for rel, content in TEMPLATES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(json.dumps(content, indent=2) + "\n")

    (state / "family_registry.json").write_text(json.dumps({
        "scalar_reduce_addr_calc_v1": {
            "family_id": "scalar_reduce_addr_calc_v1", "direction": "scalar",
            "target_bottleneck": "addr_calc_overhead", "target_region": "calc_offset",
            "status": "promising", "belief_by_parent": {"baseline": 0.6}, "attempts": 0,
            "accepted_partial_static": 0, "accepted_partial_profiled": 0,
            "accepted_final": 0, "recent_failure_modes": [], "next_policy": "continue",
        }
    }))

    (state / "patch_registry.json").write_text(json.dumps({
        "patch_001": {
            "patch_id": "patch_001", "direction": "scalar",
            "family_id": "scalar_reduce_addr_calc_v1", "status": "proposed",
            "parent_patch_id": "baseline",
            "base_commit": "abc123", "target_region": "calc_offset",
            "action": "hoist_loop_invariant", "target_metric": "scalar_cycles",
            "touch_fingerprint": ["op_kernel/sfa_mla.h:920-980:calc_offset"],
            "dependencies": [], "conflicts_with": [],
            "composability": "high", "metrics": {}, "side_effects": {}, "artifacts": {},
        }
    }))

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


def test_end_to_end_epoch_happy_path(run_dir):
    state = run_dir / "state"

    shutil.copy(FIXTURES / "sample_diagnosis.json",
                run_dir / "artifacts" / "diagnosis" / "baseline_perf_diagnosis.json")
    _advance_phase(state, "planning")

    shutil.copy(FIXTURES / "sample_plan.json",
                run_dir / "artifacts" / "plans" / "plan_epoch_001.json")
    _advance_phase(state, "rewriting")

    patch_dir = run_dir / "artifacts" / "patches" / "patch_001"
    shutil.copy(FIXTURES / "sample_patch_diff.diff", patch_dir / "patch.diff")
    shutil.copy(FIXTURES / "sample_patch_meta.json", patch_dir / "patch_meta.json")
    shutil.copy(FIXTURES / "sample_rewrite_summary.json", patch_dir / "rewrite_summary.json")
    shutil.copy(FIXTURES / "sample_eval_result.json",
                run_dir / "artifacts" / "eval_results" / "patch_001_eval.json")
    judgment_path = run_dir / "artifacts" / "judgments" / "patch_001_judgment.json"
    shutil.copy(FIXTURES / "sample_judgment.json", judgment_path)

    update_registries_from_judgment(state_dir=state, judgment_file=judgment_path)

    pr = json.loads((state / "patch_registry.json").read_text())
    assert pr["patch_001"]["status"] == "accepted_partial_static"
    fr = json.loads((state / "family_registry.json").read_text())
    assert fr["scalar_reduce_addr_calc_v1"]["accepted_partial_static"] == 1
    assert fr["scalar_reduce_addr_calc_v1"]["belief_by_parent"]["baseline"] == pytest.approx(0.65)
    assert fr["scalar_reduce_addr_calc_v1"]["attempts"] == 1

    _advance_phase(state, "stacking")
    _advance_phase(state, "reporting")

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

    # M3 invariants: bootstrap the search tree from family_registry and
    # record one stagnation reset so both state files are materialized.
    import subprocess
    import sys
    subprocess.run(
        [sys.executable, "scripts/init_search_tree.py", "--state-dir", str(state)],
        check=True, cwd=Path(__file__).parent.parent,
    )
    subprocess.run(
        [sys.executable, "-m", "perf_agent.cli.search_tree", "reset-stagnation",
         "--store", str(state / "stagnation.json"),
         "--family", "scalar_reduce_addr_calc_v1",
         "--parent", "baseline", "--J", "0.5", "--round", "1"],
        check=True,
    )
    assert (state / "search_tree.json").is_file()
    assert (state / "stagnation.json").is_file()
    tree = json.loads((state / "search_tree.json").read_text())
    assert "root" in tree["nodes"]
    assert "scalar_reduce_addr_calc_v1::baseline" in tree["nodes"]


def test_end_to_end_epoch_rejected_path_updates_failure_modes(run_dir):
    """Simulate a patch that fails compile; verify registry state transitions."""
    state = run_dir / "state"

    # Skip ahead: pretend diagnose+plan+rewrite happened; jump into eval failure.
    # EvalResult representing a compile failure (patch did not build).
    eval_fail = {
        "patch_id": "patch_001",
        "direction": "scalar",
        "compile": "fail",
        "correctness": {"primary_case": "skipped", "guard_cases": {}},
        "performance": {
            "baseline_us": 0.0, "candidate_us": 0.0, "delta_pct": 0.0,
            "repeat": 0, "warmup": 0, "metric": "none", "noise_level_pct": 0.0,
        },
        "target_metric": {
            "name": "scalar_cycles",
            "static_delta_pct": "not_analyzed",
            "profile_delta_pct": "not_profiled",
        },
        "side_effects": {},
        "logs": {"compile_log": "artifacts/logs/patch_001_compile.log"},
    }
    (run_dir / "artifacts" / "eval_results" / "patch_001_eval.json").write_text(
        json.dumps(eval_fail)
    )

    judgment_rejected = {
        "patch_id": "patch_001",
        "status": "rejected",
        "reasoning": {
            "compile_pass": False, "correctness_pass": False,
            "target_metric_improved": False, "profiled": False,
            "perf_non_regressive": False, "composable": False,
        },
        "family_update": {
            "family_id": "scalar_reduce_addr_calc_v1",
            "parent_patch_id": "baseline",
            "belief_score_delta": -0.10,
            "next_policy": "consider_different_region",
        },
        "recommendations": ["investigate_compile_error"],
    }
    jp = run_dir / "artifacts" / "judgments" / "patch_001_judgment.json"
    jp.write_text(json.dumps(judgment_rejected))

    update_registries_from_judgment(state_dir=state, judgment_file=jp)

    pr = json.loads((state / "patch_registry.json").read_text())
    assert pr["patch_001"]["status"] == "rejected"

    fr = json.loads((state / "family_registry.json").read_text())
    fam = fr["scalar_reduce_addr_calc_v1"]
    assert fam["attempts"] == 1
    assert fam["belief_by_parent"]["baseline"] == pytest.approx(0.5)  # 0.6 - 0.10
    assert fam["accepted_partial_static"] == 0
    assert "patch_001:rejected" in fam["recent_failure_modes"]

    # Refresh summary: rejected patch is NOT in active_partial_patches.
    refresh_summary(state_dir=state, artifacts_dir=run_dir / "artifacts")
    summary = json.loads((state / "summary_latest.json").read_text())
    assert summary["active_partial_patches"] == []
    assert "patch_001" in summary["recent_failures"]


def test_recent_failure_modes_caps_at_five(run_dir):
    """A family hitting >5 rejections keeps only the most recent 5."""
    state = run_dir / "state"

    # Register 7 patches, all in the same family, all rejected.
    pr_data: dict = {}
    for i in range(7):
        pid = f"patch_{i:03d}"
        pr_data[pid] = {
            "patch_id": pid, "direction": "scalar",
            "family_id": "scalar_reduce_addr_calc_v1", "status": "proposed",
            "parent_patch_id": "baseline",
            "base_commit": "abc123", "target_region": "calc_offset",
            "action": "hoist_loop_invariant", "target_metric": "scalar_cycles",
            "touch_fingerprint": [], "dependencies": [], "conflicts_with": [],
            "composability": "high", "metrics": {}, "side_effects": {}, "artifacts": {},
        }
    (state / "patch_registry.json").write_text(json.dumps(pr_data))

    for i in range(7):
        pid = f"patch_{i:03d}"
        j = {
            "patch_id": pid, "status": "rejected",
            "reasoning": {"compile_pass": False, "correctness_pass": False,
                          "target_metric_improved": False, "profiled": False,
                          "perf_non_regressive": False, "composable": False},
            "family_update": {
                "family_id": "scalar_reduce_addr_calc_v1",
                "parent_patch_id": "baseline",
                "belief_score_delta": -0.01,
                "next_policy": "keep_trying",
            },
            "recommendations": [],
        }
        jp = run_dir / "artifacts" / "judgments" / f"{pid}_judgment.json"
        jp.write_text(json.dumps(j))
        update_registries_from_judgment(state_dir=state, judgment_file=jp)

    fr = json.loads((state / "family_registry.json").read_text())
    fam = fr["scalar_reduce_addr_calc_v1"]
    assert len(fam["recent_failure_modes"]) == 5
    # Most recent 5 are patch_002..patch_006
    assert fam["recent_failure_modes"] == [
        "patch_002:rejected", "patch_003:rejected", "patch_004:rejected",
        "patch_005:rejected", "patch_006:rejected",
    ]
    assert fam["attempts"] == 7


def test_recovery_scan_detects_missing_outputs(run_dir):
    """find_incomplete_packets identifies packets whose declared output is absent."""
    # Packet 1: diagnose packet with missing output_file → incomplete
    pkt_dir_d = run_dir / "task_packets" / "diagnose"
    pkt_dir_d.mkdir(parents=True, exist_ok=True)
    diag_packet = {
        "task_id": "d_recover", "type": "diagnose",
        "enabled_directions": ["scalar"],
        "source_roots": ["fixtures/sample_repo/op_kernel"],
        "entry_files": ["fixtures/sample_repo/op_kernel/sfa_mla.h"],
        "benchmark_case": "case1",
        "output_file": str(run_dir / "artifacts" / "diagnosis" / "missing.json"),
    }
    (pkt_dir_d / "d_recover.json").write_text(json.dumps(diag_packet))

    # Packet 2: rewrite packet with all nested outputs present → complete
    pkt_dir_r = run_dir / "task_packets" / "rewrite"
    pkt_dir_r.mkdir(parents=True, exist_ok=True)
    patch_dir = run_dir / "artifacts" / "patches" / "patch_001"
    (patch_dir / "patch.diff").write_text("dummy")
    (patch_dir / "patch_meta.json").write_text("{}")
    (patch_dir / "rewrite_summary.json").write_text("{}")
    rewrite_packet = {
        "task_id": "r_complete", "type": "rewrite",
        "enabled_directions": ["scalar"],
        "patch_id": "patch_001", "direction": "scalar",
        "family_id": "f", "action": "hoist_loop_invariant",
        "target_region": "r", "target_metric": "scalar_cycles",
        "worktree": "worktrees/patch_001",
        "source_locations": [],
        "constraints": [],
        "outputs": {
            "patch_diff": str(patch_dir / "patch.diff"),
            "patch_meta": str(patch_dir / "patch_meta.json"),
            "rewrite_summary": str(patch_dir / "rewrite_summary.json"),
        },
    }
    (pkt_dir_r / "r_complete.json").write_text(json.dumps(rewrite_packet))

    # Packet 3: eval packet with missing outputs.eval_result → incomplete
    pkt_dir_e = run_dir / "task_packets" / "eval"
    pkt_dir_e.mkdir(parents=True, exist_ok=True)
    eval_packet = {
        "task_id": "e_recover", "type": "eval_profile",
        "enabled_directions": ["scalar"],
        "patch_id": "patch_002", "direction": "scalar",
        "worktree": "worktrees/patch_002", "benchmark_case": "case1",
        "guard_cases": [],
        "run_compile": True, "run_correctness": True, "run_perf": True,
        "run_static_reanalysis": False, "run_profile": False,
        "outputs": {
            "eval_result": str(run_dir / "artifacts" / "eval_results" / "never_written.json"),
        },
    }
    (pkt_dir_e / "e_recover.json").write_text(json.dumps(eval_packet))

    incomplete = find_incomplete_packets(run_dir)
    incomplete_names = {p.name for p in incomplete}
    assert incomplete_names == {"d_recover.json", "e_recover.json"}
    assert "r_complete.json" not in incomplete_names


def test_recovery_scan_handles_missing_task_packets_dir(tmp_path):
    """find_incomplete_packets returns [] when task_packets/ does not exist."""
    assert find_incomplete_packets(tmp_path) == []
