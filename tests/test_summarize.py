import json


def _seed(state_dir):
    state_dir.mkdir(exist_ok=True)
    (state_dir / "patch_registry.json").write_text(json.dumps({
        "patch_001": {
            "patch_id": "patch_001", "direction": "scalar",
            "family_id": "scalar_x", "status": "proposed",
            "parent_patch_id": "baseline",
            "base_commit": "abc", "target_region": "calc_offset",
            "action": "hoist_loop_invariant", "target_metric": "scalar_cycles",
            "touch_fingerprint": [], "dependencies": [], "conflicts_with": [],
            "composability": "unknown", "metrics": {}, "side_effects": {}, "artifacts": {},
        }
    }))
    (state_dir / "family_registry.json").write_text(json.dumps({
        "scalar_x": {
            "family_id": "scalar_x", "direction": "scalar",
            "target_bottleneck": "addr_calc_overhead", "target_region": "calc_offset",
            "status": "promising", "belief_by_parent": {"baseline": 0.5}, "attempts": 0,
            "accepted_partial_static": 0, "accepted_partial_profiled": 0,
            "accepted_final": 0, "recent_failure_modes": [], "next_policy": "continue",
        }
    }))


def test_update_registries_from_judgment(tmp_path):
    from perf_agent.tools.summarize import update_registries_from_judgment

    state = tmp_path / "state"
    _seed(state)

    judgment = tmp_path / "j.json"
    judgment.write_text(json.dumps({
        "patch_id": "patch_001", "status": "accepted_partial_static",
        "reasoning": {"compile_pass": True, "correctness_pass": True,
                      "target_metric_improved": True, "profiled": False,
                      "perf_non_regressive": True, "composable": True},
        "family_update": {"family_id": "scalar_x",
                          "parent_patch_id": "baseline",
                          "belief_score_delta": 0.05,
                          "next_policy": "profile_this_patch_before_stack"},
        "recommendations": ["run_profile"],
    }))

    update_registries_from_judgment(state_dir=state, judgment_file=judgment)

    pr = json.loads((state / "patch_registry.json").read_text())
    assert pr["patch_001"]["status"] == "accepted_partial_static"

    fr = json.loads((state / "family_registry.json").read_text())
    assert fr["scalar_x"]["belief_by_parent"]["baseline"] == 0.55
    assert fr["scalar_x"]["accepted_partial_static"] == 1
    assert fr["scalar_x"]["next_policy"] == "profile_this_patch_before_stack"


def test_atomic_write_no_partial_file(tmp_path):
    """Verify summarize uses os.replace (no partial file on crash)."""
    from perf_agent.tools import summarize

    target = tmp_path / "x.json"
    target.write_text('{"a": 1}')

    summarize._atomic_write_json(target, {"a": 2})
    assert json.loads(target.read_text()) == {"a": 2}
    assert not any(p.name.endswith(".tmp") for p in tmp_path.iterdir())


def test_summarize_full_refreshes_summary_latest(tmp_path):
    from perf_agent.tools.summarize import refresh_summary

    state = tmp_path / "state"
    artifacts = tmp_path / "artifacts"
    state.mkdir()
    artifacts.mkdir()
    _seed(state)
    fr = json.loads((state / "family_registry.json").read_text())
    fr["scalar_x"]["belief_by_parent"] = {"baseline": 0.9}
    (state / "family_registry.json").write_text(json.dumps(fr))
    (state / "summary_latest.json").write_text(json.dumps({
        "epoch_id": 0, "enabled_directions": ["scalar"],
        "dominant_direction": "unknown", "dominant_hotspot": "unknown",
        "best_family": "unknown", "active_partial_patches": [],
        "recent_failures": [], "next_recommendations": [],
    }))

    refresh_summary(state_dir=state, artifacts_dir=artifacts)

    s = json.loads((state / "summary_latest.json").read_text())
    assert s["best_family"] == "scalar_x"


# ---- Bug 3: stack_registry write path ----------------------------------------

def _stack_spec(stack_id="stack_001", status="pending_apply"):
    return {
        "stack_id": stack_id,
        "base_commit": "abc",
        "patches": ["p1", "p2"],
        "directions": ["scalar"],
        "composition_type": "same_direction",
        "apply_order": ["p2", "p1"],
        "selection_reason": ["disjoint regions"],
        "risk": ["near noise"],
        "status": status,
    }


def test_upsert_stack_from_spec_writes_valid_record(tmp_path):
    from perf_agent.tools.summarize import upsert_stack_in_registry
    from perf_agent.models.stack import StackSpec
    from perf_agent.models.state import StackRegistry

    state = tmp_path / "state"
    state.mkdir()
    spec_file = tmp_path / "stack_001.json"
    spec_file.write_text(json.dumps(_stack_spec()))

    record = upsert_stack_in_registry(state_dir=state, stack_spec_file=spec_file)
    assert record.status == "pending_apply"

    reg_data = json.loads((state / "stack_registry.json").read_text())
    # round-trips as both registry and underlying spec
    StackRegistry.model_validate(reg_data)
    assert reg_data["stack_001"]["base_commit"] == "abc"
    StackSpec.model_validate(json.loads(spec_file.read_text()))


def test_upsert_stack_maps_patch_level_status(tmp_path):
    """Supplying a patch-level status like `validated_local` must be mapped,
    not written verbatim (that would fail StackRecord validation)."""
    from perf_agent.tools.summarize import upsert_stack_in_registry

    state = tmp_path / "state"
    state.mkdir()
    spec_file = tmp_path / "stack_001.json"
    spec_file.write_text(json.dumps(_stack_spec()))

    rec = upsert_stack_in_registry(
        state_dir=state, stack_spec_file=spec_file, status="validated_local",
    )
    assert rec.status == "evaluated"

    rec = upsert_stack_in_registry(
        state_dir=state, stack_spec_file=spec_file, status="accepted_partial_static",
    )
    assert rec.status == "accepted"


def test_upsert_stack_rejects_malformed_spec(tmp_path):
    from perf_agent.tools.summarize import upsert_stack_in_registry
    from pydantic import ValidationError

    state = tmp_path / "state"
    state.mkdir()
    bad = _stack_spec()
    del bad["apply_order"]  # required
    spec_file = tmp_path / "bad.json"
    spec_file.write_text(json.dumps(bad))

    try:
        upsert_stack_in_registry(state_dir=state, stack_spec_file=spec_file)
    except ValidationError:
        return
    raise AssertionError("expected ValidationError for missing required field")


def test_current_stack_registry_validates_as_stackspec():
    """Guardrail: every entry in the checked-in `state/stack_registry.json`
    must validate as both StackRecord (report renderer) and StackSpec
    (author-intent round-trip). Prevents Bug 3 regression."""
    import pathlib
    from perf_agent.models.stack import StackSpec
    from perf_agent.models.state import StackRegistry

    repo = pathlib.Path(__file__).resolve().parents[1]
    reg_file = repo / "state" / "stack_registry.json"
    if not reg_file.is_file():
        return  # nothing to guard
    data = json.loads(reg_file.read_text() or "{}")
    StackRegistry.model_validate(data)
    for entry in data.values():
        # StackRecord keeps only a subset of fields; look up the backing spec.
        spec_file = repo / "artifacts" / "stacks" / f"{entry['stack_id']}.json"
        if spec_file.is_file():
            StackSpec.model_validate(json.loads(spec_file.read_text()))
