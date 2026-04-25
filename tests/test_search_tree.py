"""Tests for SearchTree model + search_tree CLI tree ops."""
import json
import subprocess
import sys
from pathlib import Path

from perf_agent.models.search_tree import SearchTree, TreeNode
from perf_agent.tools.search_tree import (
    close_node, insert_node, prune_node, update_v, select_frontier,
)


def test_treenode_defaults():
    n = TreeNode(node_id="fam_a::baseline", family_id="fam_a",
                 parent_patch_id="baseline", kind="open", intent="try hoist",
                 V=0.7, created_round=1, last_updated_round=1)
    assert n.children == []
    assert n.closed_patches == []


def test_tree_roundtrip():
    payload = {
        "root": "root",
        "nodes": {
            "root": {"node_id": "root", "family_id": "_root_",
                     "parent_patch_id": "baseline", "kind": "closed",
                     "intent": "", "V": 1.0,
                     "children": ["fam_a::baseline"],
                     "closed_patches": [],
                     "created_round": 0, "last_updated_round": 0},
            "fam_a::baseline": {"node_id": "fam_a::baseline",
                                "family_id": "fam_a", "parent_patch_id": "baseline",
                                "kind": "open", "intent": "hoist",
                                "V": 0.8, "created_round": 1,
                                "last_updated_round": 1},
        },
    }
    t = SearchTree.model_validate(payload)
    assert t.nodes["fam_a::baseline"].V == 0.8
    assert t.nodes["root"].children == ["fam_a::baseline"]


def test_V_range():
    import pytest
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        TreeNode(node_id="x", family_id="f", parent_patch_id="baseline",
                 kind="open", intent="i", V=1.5,
                 created_round=0, last_updated_round=0)


def _empty_tree(path: Path):
    path.write_text(json.dumps({
        "root": "root",
        "nodes": {
            "root": {"node_id": "root", "family_id": "_root_",
                     "parent_patch_id": "baseline", "kind": "closed",
                     "intent": "", "V": 1.0, "children": [],
                     "closed_patches": [], "created_round": 0,
                     "last_updated_round": 0},
        },
    }))


def test_insert_appends_child(tmp_path):
    tree = tmp_path / "search_tree.json"
    _empty_tree(tree)

    res = insert_node(tree_path=tree, parent_node_id="root",
                      family_id="fam_a", parent_patch_id="baseline",
                      intent="hoist", V=0.8, round_n=1)
    assert res["ok"] is True
    assert res["node_id"] == "fam_a::baseline"

    data = json.loads(tree.read_text())
    assert data["nodes"]["root"]["children"] == ["fam_a::baseline"]
    assert data["nodes"]["fam_a::baseline"]["kind"] == "open"


def test_update_v(tmp_path):
    tree = tmp_path / "search_tree.json"
    _empty_tree(tree)
    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_a", parent_patch_id="baseline",
                intent="x", V=0.5, round_n=1)

    update_v(tree_path=tree, node_id="fam_a::baseline", V=0.2, round_n=5)
    data = json.loads(tree.read_text())
    assert data["nodes"]["fam_a::baseline"]["V"] == 0.2
    assert data["nodes"]["fam_a::baseline"]["last_updated_round"] == 5


def test_prune_removes_from_children(tmp_path):
    tree = tmp_path / "search_tree.json"
    _empty_tree(tree)
    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_a", parent_patch_id="baseline",
                intent="x", V=0.5, round_n=1)

    prune_node(tree_path=tree, node_id="fam_a::baseline", reason="stagnation")

    data = json.loads(tree.read_text())
    assert "fam_a::baseline" not in data["nodes"]
    assert "fam_a::baseline" not in data["nodes"]["root"]["children"]


def test_close_attaches_patch(tmp_path):
    tree = tmp_path / "search_tree.json"
    _empty_tree(tree)
    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_a", parent_patch_id="baseline",
                intent="x", V=0.5, round_n=1)

    close_node(tree_path=tree, node_id="fam_a::baseline",
               patch_id="p_1", J=12.3)

    data = json.loads(tree.read_text())
    n = data["nodes"]["fam_a::baseline"]
    assert n["kind"] == "closed"
    assert n["closed_patches"] == ["p_1"]


def test_select_returns_top_V_open(tmp_path):
    tree = tmp_path / "search_tree.json"
    stag = tmp_path / "stagnation.json"
    _empty_tree(tree)
    stag.write_text("{}")

    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_high", parent_patch_id="baseline",
                intent="x", V=0.9, round_n=1)
    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_low", parent_patch_id="baseline",
                intent="y", V=0.3, round_n=1)

    picked = select_frontier(tree_path=tree, stagnation_path=stag,
                             K_rewrite=3, K_perf=5, top_n=1)
    assert len(picked) == 1
    assert picked[0]["node_id"] == "fam_high::baseline"


def test_select_filters_stagnated(tmp_path):
    tree = tmp_path / "search_tree.json"
    stag = tmp_path / "stagnation.json"
    _empty_tree(tree)

    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_a", parent_patch_id="baseline",
                intent="x", V=0.9, round_n=1)
    stag.write_text(json.dumps({
        "fam_a::baseline": {"rewrite_fail_streak": 3, "perf_no_best_streak": 0,
                            "best_J_so_far": 0.0, "last_round": 1}
    }))

    picked = select_frontier(tree_path=tree, stagnation_path=stag,
                             K_rewrite=3, K_perf=5, top_n=10)
    assert picked == []


def test_cli_insert_and_select(tmp_path):
    tree = tmp_path / "search_tree.json"
    stag = tmp_path / "stagnation.json"
    _empty_tree(tree)
    stag.write_text("{}")

    subprocess.run([sys.executable, "-m", "perf_agent.cli.search_tree",
                    "insert",
                    "--tree", str(tree),
                    "--parent-node", "root",
                    "--family", "fam_a", "--parent", "baseline",
                    "--intent", "hoist", "--V", "0.8",
                    "--round", "1"], check=True)

    res = subprocess.run([sys.executable, "-m", "perf_agent.cli.search_tree",
                          "select",
                          "--tree", str(tree),
                          "--stagnation", str(stag),
                          "--K-rewrite", "3", "--K-perf", "5",
                          "--top", "5"],
                         capture_output=True, text=True, check=True)
    payload = json.loads(res.stdout.strip())
    assert len(payload) == 1
    assert payload[0]["node_id"] == "fam_a::baseline"
def test_select_ignores_closed_nodes(tmp_path):
    tree = tmp_path / "search_tree.json"
    stag = tmp_path / "stagnation.json"
    _empty_tree(tree)
    stag.write_text("{}")

    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_a", parent_patch_id="baseline",
                intent="x", V=0.9, round_n=1)
    close_node(tree_path=tree, node_id="fam_a::baseline",
               patch_id="p_1", J=10.0)

    picked = select_frontier(tree_path=tree, stagnation_path=stag,
                             K_rewrite=3, K_perf=5, top_n=10)
    assert picked == []


def test_init_search_tree_from_family_registry(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / "family_registry.json").write_text(json.dumps({
        "fam_a": {"family_id": "fam_a", "direction": "scalar",
                  "target_bottleneck": "x", "target_region": "y",
                  "status": "promising",
                  "belief_by_parent": {"baseline": 0.6}, "attempts": 0,
                  "accepted_partial_static": 0, "accepted_partial_profiled": 0,
                  "accepted_final": 0, "recent_failure_modes": [],
                  "next_policy": "n"},
        "fam_b": {"family_id": "fam_b", "direction": "scalar",
                  "target_bottleneck": "x", "target_region": "y",
                  "status": "exhausted",
                  "belief_by_parent": {"baseline": 0.1}, "attempts": 5,
                  "accepted_partial_static": 0, "accepted_partial_profiled": 0,
                  "accepted_final": 0, "recent_failure_modes": [],
                  "next_policy": "n"},
    }))

    subprocess.run([sys.executable, "scripts/init_search_tree.py",
                    "--state-dir", str(state_dir)], check=True)

    data = json.loads((state_dir / "search_tree.json").read_text())
    assert "fam_a::baseline" in data["nodes"]
    assert data["nodes"]["fam_a::baseline"]["kind"] == "open"
    assert "fam_b::baseline" not in data["nodes"]
    assert data["nodes"]["root"]["children"] == ["fam_a::baseline"]


def test_select_filters_by_direction(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    tree = state_dir / "search_tree.json"
    stag = state_dir / "stagnation.json"
    _empty_tree(tree)
    stag.write_text("{}")

    (state_dir / "family_registry.json").write_text(json.dumps({
        "fam_scalar": {"family_id": "fam_scalar", "direction": "scalar",
                       "target_bottleneck": "x", "target_region": "y",
                       "status": "promising",
                       "belief_by_parent": {"baseline": 0.6}, "attempts": 0,
                       "accepted_partial_static": 0, "accepted_partial_profiled": 0,
                       "accepted_final": 0, "recent_failure_modes": [],
                       "next_policy": "n"},
        "fam_transfer": {"family_id": "fam_transfer", "direction": "transfer",
                         "target_bottleneck": "x", "target_region": "y",
                         "status": "promising",
                         "belief_by_parent": {"baseline": 0.6}, "attempts": 0,
                         "accepted_partial_static": 0, "accepted_partial_profiled": 0,
                         "accepted_final": 0, "recent_failure_modes": [],
                         "next_policy": "n"},
    }))
    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_scalar", parent_patch_id="baseline",
                intent="x", V=0.9, round_n=1)
    insert_node(tree_path=tree, parent_node_id="root",
                family_id="fam_transfer", parent_patch_id="baseline",
                intent="y", V=0.8, round_n=1)

    picked = select_frontier(tree_path=tree, stagnation_path=stag,
                             K_rewrite=3, K_perf=5, top_n=10,
                             direction="scalar", state_dir=state_dir)
    assert len(picked) == 1
    assert picked[0]["family_id"] == "fam_scalar"


def test_cli_select_emits_failure_envelope_on_missing_tree(tmp_path):
    """select on a malformed tree emits {'ok': false, ...} and exits non-zero."""
    bad_tree = tmp_path / "search_tree.json"
    bad_tree.write_text("not valid json")
    stag = tmp_path / "stagnation.json"
    stag.write_text("{}")

    res = subprocess.run(
        [sys.executable, "-m", "perf_agent.cli.search_tree", "select",
         "--tree", str(bad_tree),
         "--stagnation", str(stag),
         "--K-rewrite", "3", "--K-perf", "5", "--top", "1"],
        capture_output=True, text=True,
    )
    assert res.returncode != 0
    payload = json.loads(res.stdout.strip())
    assert payload["ok"] is False
    assert "error" in payload
