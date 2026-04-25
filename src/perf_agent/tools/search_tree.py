"""search_tree.json + stagnation.json maintenance.

Currently implements the stagnation portion (M2). Tree CRUD is added in M3.
All mutators do read-modify-write tmp+rename and operate on a single file.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Literal

from perf_agent.models.stagnation import StagnationEntry, StagnationStore


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _load_store(path: Path) -> StagnationStore:
    text = path.read_text() if path.is_file() else "{}"
    return StagnationStore.model_validate(json.loads(text or "{}"))


def _save_store(path: Path, store: StagnationStore) -> None:
    _atomic_write_json(path, store.model_dump(mode="json"))


def _key(family_id: str, parent_patch_id: str) -> str:
    return f"{family_id}::{parent_patch_id}"


def inc_stagnation(
    *,
    store_path: Path,
    kind: Literal["rewrite_fail", "perf_no_best"],
    family_id: str,
    parent_patch_id: str,
    K_rewrite: int,
    K_perf: int,
    round_n: int,
    J: float | None = None,
) -> dict:
    store = _load_store(store_path)
    key = _key(family_id, parent_patch_id)
    entry = store.root.get(key, StagnationEntry())

    if kind == "rewrite_fail":
        entry.rewrite_fail_streak += 1
        K_used = K_rewrite
        streak = entry.rewrite_fail_streak
    elif kind == "perf_no_best":
        if J is None:
            raise ValueError("perf_no_best requires --J")
        entry.perf_no_best_streak += 1
        K_used = K_perf
        streak = entry.perf_no_best_streak
    else:
        raise ValueError(f"unknown kind: {kind}")

    entry.last_round = round_n
    store.root[key] = entry
    _save_store(store_path, store)

    return {"ok": True, "streak": streak, "should_prune": streak >= K_used, "K": K_used}


def reset_stagnation(
    *,
    store_path: Path,
    family_id: str,
    parent_patch_id: str,
    J: float,
    round_n: int,
) -> dict:
    store = _load_store(store_path)
    key = _key(family_id, parent_patch_id)
    entry = store.root.get(key, StagnationEntry())
    entry.rewrite_fail_streak = 0
    entry.perf_no_best_streak = 0
    entry.best_J_so_far = J
    entry.last_round = round_n
    store.root[key] = entry
    _save_store(store_path, store)
    return {"ok": True, "best_J_so_far": J}


def rebuild_stagnation(*, state_dir: Path, store_path: Path) -> dict:
    """Replay history: walk patch_registry in deterministic order, applying
    each patch's judgment as if it had just happened. The "round_n" is the
    enumeration index — its absolute value does not matter for correctness,
    only the relative ordering of streaks vs resets does.

    To distinguish "rewrite failed" (stagnation kind=rewrite_fail) from
    "rewrite succeeded but eval missed best" (stagnation kind=perf_no_best),
    we prefer `rewrite_summary.status == "failed_safely"` when the artifact
    is present, falling back to `judgment.reasoning.compile_pass == False`.
    Both signals can rot independently; the dual check makes rebuild robust
    against either field shifting.
    """
    from perf_agent.models.judgment import Judgment
    from perf_agent.models.state import PatchRegistry

    pr_path = state_dir / "patch_registry.json"
    pr = PatchRegistry.model_validate(json.loads(pr_path.read_text()))

    # Deterministic order: by patch_id (stable). Real history would use timestamps;
    # for v1 patch_id ordering is sufficient since plan generates ids monotonically.
    patches = sorted(pr.root.values(), key=lambda p: p.patch_id)

    # Reset target store.
    _save_store(store_path, StagnationStore.model_validate({}))

    for round_n, patch in enumerate(patches, start=1):
        jpath = patch.artifacts.get("judgment")
        if not jpath or not Path(jpath).is_file():
            continue
        j = Judgment.model_validate(json.loads(Path(jpath).read_text()))
        family_id = patch.family_id
        parent = patch.parent_patch_id

        # Primary signal: rewrite_summary.status if its artifact exists.
        rs_path = patch.artifacts.get("rewrite_summary")
        rewrite_failed = False
        if rs_path and Path(rs_path).is_file():
            try:
                rs = json.loads(Path(rs_path).read_text())
                rewrite_failed = rs.get("status") == "failed_safely"
            except Exception:  # noqa: BLE001
                rewrite_failed = False
        # Fallback: reasoning.compile_pass == False on a rejected judgment.
        if not rewrite_failed and j.status == "rejected":
            rewrite_failed = not j.reasoning.get("compile_pass", True)

        if rewrite_failed:
            inc_stagnation(store_path=store_path, kind="rewrite_fail",
                           family_id=family_id, parent_patch_id=parent,
                           K_rewrite=10**9, K_perf=10**9, round_n=round_n)
            # K=∞ here so should_prune never triggers during rebuild.
        elif j.status in {"accepted_partial_static", "accepted_partial_profiled",
                          "accepted_final"}:
            J = float(patch.metrics.get("perf_delta_pct", 0.0))
            reset_stagnation(store_path=store_path, family_id=family_id,
                             parent_patch_id=parent, J=J, round_n=round_n)
        elif j.status == "rejected":
            J = float(patch.metrics.get("perf_delta_pct", 0.0))
            inc_stagnation(store_path=store_path, kind="perf_no_best",
                           family_id=family_id, parent_patch_id=parent,
                           K_rewrite=10**9, K_perf=10**9, J=J, round_n=round_n)

    return {"ok": True, "patches_seen": len(patches)}


# ---------------------------------------------------------------------------
# M3.2 — Tree CRUD
# ---------------------------------------------------------------------------

from perf_agent.models.search_tree import SearchTree, TreeNode  # noqa: E402


def _load_tree(path: Path) -> SearchTree:
    text = path.read_text() if path.is_file() else json.dumps({"root": "root", "nodes": {}})
    return SearchTree.model_validate(json.loads(text))


def _save_tree(path: Path, tree: SearchTree) -> None:
    _atomic_write_json(path, tree.model_dump(mode="json"))


def _node_id(family_id: str, parent_patch_id: str) -> str:
    return f"{family_id}::{parent_patch_id}"


def insert_node(
    *,
    tree_path: Path,
    parent_node_id: str,
    family_id: str,
    parent_patch_id: str,
    intent: str,
    V: float,
    round_n: int,
) -> dict:
    tree = _load_tree(tree_path)
    if parent_node_id not in tree.nodes:
        return {"ok": False, "error": "parent_node_not_found",
                "node_id": parent_node_id}

    nid = _node_id(family_id, parent_patch_id)
    if nid in tree.nodes:
        return {"ok": False, "error": "node_exists", "node_id": nid}

    node = TreeNode(node_id=nid, family_id=family_id,
                    parent_patch_id=parent_patch_id, kind="open",
                    intent=intent, V=V,
                    created_round=round_n, last_updated_round=round_n)
    tree.nodes[nid] = node
    parent = tree.nodes[parent_node_id]
    if nid not in parent.children:
        parent.children.append(nid)
    _save_tree(tree_path, tree)
    return {"ok": True, "node_id": nid, "kind": "open"}


def update_v(*, tree_path: Path, node_id: str, V: float, round_n: int) -> dict:
    tree = _load_tree(tree_path)
    if node_id not in tree.nodes:
        return {"ok": False, "error": "node_not_found", "node_id": node_id}
    node = tree.nodes[node_id]
    node.V = V
    node.last_updated_round = round_n
    _save_tree(tree_path, tree)
    return {"ok": True, "node_id": node_id, "V": V}


def prune_node(*, tree_path: Path, node_id: str, reason: str) -> dict:
    tree = _load_tree(tree_path)
    if node_id not in tree.nodes:
        return {"ok": False, "error": "node_not_found", "node_id": node_id}
    for n in tree.nodes.values():
        if node_id in n.children:
            n.children = [c for c in n.children if c != node_id]
    del tree.nodes[node_id]
    _save_tree(tree_path, tree)
    return {"ok": True, "node_id": node_id, "pruned": True, "reason": reason}


def close_node(*, tree_path: Path, node_id: str, patch_id: str, J: float) -> dict:
    tree = _load_tree(tree_path)
    if node_id not in tree.nodes:
        return {"ok": False, "error": "node_not_found", "node_id": node_id}
    node = tree.nodes[node_id]
    node.kind = "closed"
    if patch_id not in node.closed_patches:
        node.closed_patches.append(patch_id)
    _save_tree(tree_path, tree)
    return {"ok": True, "node_id": node_id, "kind": "closed", "J": J}


# ---------------------------------------------------------------------------
# M3.3 — Frontier selection
# ---------------------------------------------------------------------------

def select_frontier(
    *,
    tree_path: Path,
    stagnation_path: Path,
    K_rewrite: int,
    K_perf: int,
    top_n: int,
    direction: str | None = None,
    state_dir: Path | None = None,
) -> list[dict]:
    """Pick top-N open frontier nodes by V, filtered by stagnation streaks.

    When `direction` is supplied, also filter to nodes whose family belongs
    to that direction. Requires `state_dir` so we can read family_registry
    to resolve family→direction.
    """
    tree = _load_tree(tree_path)
    store = _load_store(stagnation_path)

    family_direction: dict[str, str] = {}
    if direction is not None:
        if state_dir is None:
            raise ValueError("--direction requires --state-dir")
        from perf_agent.models.state import FamilyRegistry
        fr_path = state_dir / "family_registry.json"
        if fr_path.is_file():
            fr = FamilyRegistry.model_validate(json.loads(fr_path.read_text()))
            family_direction = {fid: rec.direction.value
                                for fid, rec in fr.root.items()}

    candidates = []
    for node in tree.nodes.values():
        if node.kind != "open":
            continue
        if direction is not None and family_direction.get(node.family_id) != direction:
            continue
        key = _key(node.family_id, node.parent_patch_id)
        entry = store.root.get(key)
        if entry is not None:
            if entry.rewrite_fail_streak >= K_rewrite:
                continue
            if entry.perf_no_best_streak >= K_perf:
                continue
        candidates.append(node)

    candidates.sort(key=lambda n: (-n.V, n.node_id))
    return [n.model_dump(mode="json") for n in candidates[:top_n]]
