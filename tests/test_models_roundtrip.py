"""Round-trip tests for all pydantic models. Fixtures derived from spec §9/§10."""
import pytest
from pydantic import ValidationError


def test_common_imports():
    from perf_agent.models.common import Direction, PatchStatus, SourceLocation, TaskType
    assert Direction.SCALAR == "scalar"
    assert PatchStatus.PROPOSED == "proposed"
    assert TaskType.DIAGNOSE == "diagnose"
    loc = SourceLocation(file="x.h", line_start=1, line_end=10)
    assert loc.line_end == 10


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
            "parent_patch_id": "baseline",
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
    assert p.patch_specs[0].parent_patch_id == "baseline"

    bad = {**payload, "patch_specs": [{**payload["patch_specs"][0], "family_id": "nope"}]}
    with pytest.raises(ValidationError, match="family_id"):
        Plan.model_validate(bad)

    bad2 = {**payload, "patch_specs": [{**payload["patch_specs"][0], "action": "merge_guard"}]}
    with pytest.raises(ValidationError, match="action"):
        Plan.model_validate(bad2)


def test_patch_meta_and_rewrite_summary():
    from perf_agent.models.patch import PatchMeta, RewriteSummary
    meta = PatchMeta(
        patch_id="patch_001", parent_patch_id="baseline", direction="scalar",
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


def test_judgment_and_stack():
    from perf_agent.models.judgment import Judgment
    from perf_agent.models.stack import StackSpec
    j = Judgment.model_validate({
        "patch_id": "patch_001",
        "status": "accepted_partial_static",
        "reasoning": {"compile_pass": True, "correctness_pass": True, "target_metric_improved": True,
                      "profiled": False, "perf_non_regressive": True, "composable": True},
        "family_update": {"family_id": "scalar_reduce_addr_calc_v1",
                          "parent_patch_id": "baseline",
                          "belief_score_delta": 0.05, "next_policy": "profile_this_patch_before_stack"},
        "recommendations": ["run_profile", "keep_in_partial_pool"],
    })
    assert j.status == "accepted_partial_static"
    assert j.family_update.parent_patch_id == "baseline"

    s = StackSpec.model_validate({
        "stack_id": "stack_001", "base_commit": "abc123",
        "patches": ["patch_001", "patch_004"], "directions": ["scalar"],
        "composition_type": "same_direction",
        "apply_order": ["patch_001", "patch_004"],
        "selection_reason": ["both partial", "no conflicts"], "risk": ["lifetime"],
        "status": "pending_apply",
        "parent_links": {"patch_001": "baseline", "patch_004": "patch_001"},
    })
    assert s.apply_order == ["patch_001", "patch_004"]
    assert s.parent_links == {"patch_001": "baseline", "patch_004": "patch_001"}

    with pytest.raises(ValidationError, match="apply_order"):
        StackSpec.model_validate({**s.model_dump(), "apply_order": ["patch_001"]})

    with pytest.raises(ValidationError, match="composition_type"):
        StackSpec.model_validate({**s.model_dump(), "directions": ["scalar", "transfer"]})


def test_task_packet_discriminator():
    from perf_agent.models.task_packet import load_task_packet
    diag = {"task_id": "d1", "type": "diagnose", "enabled_directions": ["scalar"],
            "source_roots": ["op_kernel/"], "entry_files": ["sfa_mla.h"],
            "benchmark_case": "case1", "output_file": "out.json"}
    p = load_task_packet(diag)
    assert p.type == "diagnose"
    assert p.benchmark_case == "case1"


def test_state_models():
    from perf_agent.models.state import FamilyRegistry, RunState, SummaryLatest
    rs = RunState.model_validate({
        "task_id": "perf_opt_sfa_mla_001", "phase": "baseline_diagnosis",
        "epoch_id": 0, "baseline_commit": "abc123",
        "enabled_directions": ["scalar"], "current_direction": "scalar",
        "next_tasks": ["task_packets/diagnose/x.json"],
        "budgets": {"max_patches_per_epoch": 4, "max_profile_runs_per_epoch": 2,
                    "max_stack_trials_per_epoch": 2, "max_failed_rewrites_per_family": 3,
                    "stagnation_K_rewrite": 3, "stagnation_K_perf": 5},
    })
    assert rs.epoch_id == 0
    assert rs.budgets.stagnation_K_rewrite == 3
    assert rs.budgets.stagnation_K_perf == 5

    fr = FamilyRegistry.model_validate({
        "scalar_x": {"family_id": "scalar_x", "direction": "scalar",
                     "target_bottleneck": "x", "target_region": "y",
                     "status": "promising", "belief_by_parent": {"baseline": 0.6}, "attempts": 0,
                     "accepted_partial_static": 0, "accepted_partial_profiled": 0,
                     "accepted_final": 0, "recent_failure_modes": [], "next_policy": "continue"}
    })
    assert "scalar_x" in fr.root
    assert fr.root["scalar_x"].belief_by_parent == {"baseline": 0.6}

    s = SummaryLatest.model_validate({
        "epoch_id": 0, "enabled_directions": ["scalar"],
        "dominant_direction": "unknown", "dominant_hotspot": "unknown",
        "best_family": "unknown", "active_partial_patches": [],
        "recent_failures": [], "next_recommendations": ["run baseline diagnosis"],
    })
    assert s.epoch_id == 0
