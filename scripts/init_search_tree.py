"""Bootstrap state/search_tree.json from state/family_registry.json.

Root already exists as a closed sentinel with parent_patch_id=BASELINE_PARENT.
Each 'promising' family produces one open frontier node at (family, baseline).
V defaults to the max belief_by_parent, clamped to [0, 1].

Refuses to clobber an existing populated tree unless --force is given.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from perf_agent.models.common import BASELINE_PARENT
from perf_agent.models.state import FamilyRegistry
from perf_agent.tools.search_tree import _atomic_write_json, insert_node


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--state-dir", type=Path, default=Path("state"))
    p.add_argument("--force", action="store_true",
                   help="Overwrite an existing populated tree.")
    args = p.parse_args()

    tree_path = args.state_dir / "search_tree.json"
    if tree_path.is_file() and not args.force:
        try:
            existing = json.loads(tree_path.read_text())
            populated = len(existing.get("nodes", {})) > 1
        except Exception:
            populated = False
        if populated:
            print(f"refusing to overwrite populated tree at {tree_path}; "
                  f"pass --force to clobber")
            raise SystemExit(2)

    _atomic_write_json(tree_path, {
        "root": "root",
        "nodes": {
            "root": {"node_id": "root", "family_id": "_root_",
                     "parent_patch_id": BASELINE_PARENT, "kind": "closed",
                     "intent": "", "V": 1.0, "children": [],
                     "closed_patches": [], "created_round": 0,
                     "last_updated_round": 0},
        },
    })

    fr = FamilyRegistry.model_validate(
        json.loads((args.state_dir / "family_registry.json").read_text()))

    inserted = 0
    for fam in fr.root.values():
        if fam.status != "promising":
            continue
        V_raw = max(fam.belief_by_parent.values()) if fam.belief_by_parent else 0.5
        V = max(0.0, min(1.0, V_raw))
        res = insert_node(tree_path=tree_path, parent_node_id="root",
                          family_id=fam.family_id, parent_patch_id=BASELINE_PARENT,
                          intent=fam.next_policy[:80] or "seed", V=V,
                          round_n=0)
        if res.get("ok"):
            inserted += 1

    print(f"inserted {inserted} frontier node(s) into {tree_path}")


if __name__ == "__main__":
    main()
