"""Tests for StagnationStore model and search_tree CLI stagnation ops."""
import json

from pathlib import Path

from perf_agent.models.stagnation import StagnationEntry, StagnationStore
from perf_agent.tools.search_tree import inc_stagnation, reset_stagnation


def test_entry_defaults():
    e = StagnationEntry()
    assert e.rewrite_fail_streak == 0
    assert e.perf_no_best_streak == 0
    assert e.best_J_so_far == 0.0
    assert e.last_round == 0


def test_store_roundtrip():
    payload = {
        "fam_a::baseline": {
            "rewrite_fail_streak": 1, "perf_no_best_streak": 2,
            "best_J_so_far": 12.3, "last_round": 7,
        }
    }
    s = StagnationStore.model_validate(payload)
    assert s.root["fam_a::baseline"].best_J_so_far == 12.3
    assert json.loads(s.model_dump_json())["fam_a::baseline"]["last_round"] == 7


def _empty_store(p: Path):
    p.write_text("{}")


def test_inc_rewrite_fail(tmp_path):
    store = tmp_path / "stagnation.json"
    _empty_store(store)

    res = inc_stagnation(store_path=store, kind="rewrite_fail",
                        family_id="fam_a", parent_patch_id="baseline",
                        K_rewrite=3, K_perf=5, round_n=1)
    assert res["streak"] == 1
    assert res["should_prune"] is False
    assert res["K"] == 3

    res = inc_stagnation(store_path=store, kind="rewrite_fail",
                        family_id="fam_a", parent_patch_id="baseline",
                        K_rewrite=3, K_perf=5, round_n=2)
    res = inc_stagnation(store_path=store, kind="rewrite_fail",
                        family_id="fam_a", parent_patch_id="baseline",
                        K_rewrite=3, K_perf=5, round_n=3)
    assert res["streak"] == 3
    assert res["should_prune"] is True


def test_inc_perf_no_best_compares_J(tmp_path):
    store = tmp_path / "stagnation.json"
    _empty_store(store)

    reset_stagnation(store_path=store, family_id="fam_a",
                     parent_patch_id="baseline", J=10.0, round_n=1)
    res = inc_stagnation(store_path=store, kind="perf_no_best",
                         family_id="fam_a", parent_patch_id="baseline",
                         K_rewrite=3, K_perf=5, J=8.0, round_n=2)
    assert res["streak"] == 1


def test_reset_clears_both_streaks(tmp_path):
    store = tmp_path / "stagnation.json"
    _empty_store(store)

    inc_stagnation(store_path=store, kind="rewrite_fail",
                   family_id="fam_a", parent_patch_id="baseline",
                   K_rewrite=3, K_perf=5, round_n=1)
    inc_stagnation(store_path=store, kind="perf_no_best",
                   family_id="fam_a", parent_patch_id="baseline",
                   K_rewrite=3, K_perf=5, J=5.0, round_n=2)

    reset_stagnation(store_path=store, family_id="fam_a",
                     parent_patch_id="baseline", J=20.0, round_n=3)

    data = json.loads(store.read_text())
    e = data["fam_a::baseline"]
    assert e["rewrite_fail_streak"] == 0
    assert e["perf_no_best_streak"] == 0
    assert e["best_J_so_far"] == 20.0


import subprocess
import sys

from perf_agent.tools.search_tree import rebuild_stagnation


def test_rebuild_from_judgments(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    artifacts = tmp_path / "artifacts" / "judgments"
    artifacts.mkdir(parents=True)

    (state_dir / "patch_registry.json").write_text(json.dumps({
        "p_1": {"patch_id": "p_1", "parent_patch_id": "baseline",
                "direction": "scalar", "family_id": "fam_a",
                "status": "rejected", "base_commit": "abc", "target_region": "y",
                "action": "x", "target_metric": "m", "touch_fingerprint": [],
                "dependencies": [], "conflicts_with": [], "composability": "high",
                "metrics": {}, "side_effects": {}, "artifacts": {
                    "judgment": str(artifacts / "p_1_judgment.json")
                }},
        "p_2": {"patch_id": "p_2", "parent_patch_id": "baseline",
                "direction": "scalar", "family_id": "fam_a",
                "status": "accepted_partial_static", "base_commit": "abc",
                "target_region": "y", "action": "x", "target_metric": "m",
                "touch_fingerprint": [], "dependencies": [], "conflicts_with": [],
                "composability": "high",
                "metrics": {"perf_delta_pct": 1.5, "noise_level_pct": 0.5, "p50_us": 100.0},
                "side_effects": {}, "artifacts": {
                    "judgment": str(artifacts / "p_2_judgment.json")
                }},
    }))
    (artifacts / "p_1_judgment.json").write_text(json.dumps({
        "patch_id": "p_1", "status": "rejected",
        "reasoning": {"compile_pass": False, "correctness_pass": False,
                      "target_metric_improved": False, "profiled": False,
                      "perf_non_regressive": False, "composable": False},
        "family_update": {"family_id": "fam_a", "parent_patch_id": "baseline",
                          "belief_score_delta": -0.1, "next_policy": "x"},
        "recommendations": [],
    }))
    (artifacts / "p_2_judgment.json").write_text(json.dumps({
        "patch_id": "p_2", "status": "accepted_partial_static",
        "reasoning": {"compile_pass": True, "correctness_pass": True,
                      "target_metric_improved": True, "profiled": False,
                      "perf_non_regressive": True, "composable": True},
        "family_update": {"family_id": "fam_a", "parent_patch_id": "baseline",
                          "belief_score_delta": 0.1, "next_policy": "x"},
        "recommendations": [],
    }))

    store_path = state_dir / "stagnation.json"
    rebuild_stagnation(state_dir=state_dir, store_path=store_path)

    data = json.loads(store_path.read_text())
    e = data["fam_a::baseline"]
    assert e["rewrite_fail_streak"] == 0
    assert e["best_J_so_far"] == 1.5


def test_cli_inc_stagnation(tmp_path):
    store = tmp_path / "stagnation.json"
    store.write_text("{}")
    res = subprocess.run([sys.executable, "-m", "perf_agent.cli.search_tree",
                          "inc-stagnation",
                          "--store", str(store),
                          "--kind", "rewrite_fail",
                          "--family", "fam_a",
                          "--parent", "baseline",
                          "--K-rewrite", "3", "--K-perf", "5",
                          "--round", "1"],
                         capture_output=True, text=True, check=True)
    payload = json.loads(res.stdout.strip())
    assert payload["ok"] is True
    assert payload["streak"] == 1
    assert payload["should_prune"] is False
