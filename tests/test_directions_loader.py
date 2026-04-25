import json

import pytest


def test_load_scalar_plugin():
    from perf_agent.directions.loader import load_direction
    p = load_direction("scalar")
    assert p.direction == "scalar"
    assert p.enabled_in_v1 is True
    assert "hoist_loop_invariant" in p.allowed_actions
    assert set(p.actions.keys()).issubset(set(p.allowed_actions))
    assert p.rewrite_rules_path.is_file()
    assert p.planner_prompt_path.is_file()
    assert p.judge_rules_path.is_file()


def test_actions_subset_of_allowed(tmp_path):
    """Loader rejects actions.json keys not declared in direction.json.allowed_actions."""
    from perf_agent.directions.loader import load_direction
    d = tmp_path / "directions" / "bad"
    d.mkdir(parents=True)
    (d / "direction.json").write_text(json.dumps({
        "direction": "scalar", "enabled_in_v1": True,
        "target_metrics": [], "allowed_actions": ["a"], "forbidden_changes": [],
    }))
    (d / "actions.json").write_text(json.dumps({
        "a": {"applies_when": [], "expected_effect": {}, "risks": [], "composability": "high"},
        "b": {"applies_when": [], "expected_effect": {}, "risks": [], "composability": "high"},
    }))
    (d / "rewrite_rules.md").write_text("x")
    (d / "planner_prompt.md").write_text("x")
    (d / "judge_rules.md").write_text("x")
    with pytest.raises(ValueError, match="not in allowed_actions"):
        load_direction("bad", root=tmp_path / "directions")


def test_missing_file_message_is_readable(tmp_path):
    from perf_agent.directions.loader import load_direction
    with pytest.raises(FileNotFoundError, match="direction.json"):
        load_direction("nonexistent", root=tmp_path)
