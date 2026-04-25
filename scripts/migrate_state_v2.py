"""One-shot migration: state schema v1 -> v2.

v2 adds:
- FamilyRecord.belief_by_parent (dict)  <- from belief_score (scalar)
- PatchRecord.parent_patch_id (= BASELINE_PARENT if missing)
- Budgets.stagnation_K_rewrite / stagnation_K_perf (= 3 / 5 if missing)

Backs up state/ to state.backup_<ts>/ before mutating.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

from perf_agent.models.common import BASELINE_PARENT


def _migrate_family_registry(data: dict) -> dict:
    for fam in data.values():
        if "belief_score" in fam and "belief_by_parent" not in fam:
            fam["belief_by_parent"] = {BASELINE_PARENT: fam.pop("belief_score")}
    return data


def _migrate_patch_registry(data: dict) -> dict:
    for patch in data.values():
        if "parent_patch_id" not in patch:
            patch["parent_patch_id"] = BASELINE_PARENT
    return data


def _migrate_run_state(data: dict) -> dict:
    b = data.get("budgets", {})
    b.setdefault("stagnation_K_rewrite", 3)
    b.setdefault("stagnation_K_perf", 5)
    data["budgets"] = b
    return data


_MIGRATIONS = {
    "family_registry.json": _migrate_family_registry,
    "patch_registry.json": _migrate_patch_registry,
    "run_state.json": _migrate_run_state,
}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--state-dir", type=Path, default=Path("state"))
    args = p.parse_args()

    backup = args.state_dir.parent / f"state.backup_{int(time.time())}"
    shutil.copytree(args.state_dir, backup)
    print(f"backed up state -> {backup}")

    migrated = []
    for name, fn in _MIGRATIONS.items():
        path = args.state_dir / name
        if not path.is_file():
            continue
        data = json.loads(path.read_text())
        data = fn(data)
        path.write_text(json.dumps(data, indent=2))
        migrated.append(name)
    print(f"migrated: {migrated}")


if __name__ == "__main__":
    main()
