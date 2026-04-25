# Search Tree + Stagnation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 perf-agent 的 reject 从一次性事件改为滑动窗口判定，并把搜索过程显式建模为 (family, parent) 二元上下文的可观测树，避免多 epoch 中有价值 patch 的遗漏。

**Architecture:** 新增两个状态文件（`state/search_tree.json` + `state/stagnation.json`）和一个 CLI 工具（`tools/search_tree.py`）作为唯一改写入口；扩展 PatchRecord/PatchMeta/PatchSpec 加 `parent_patch_id`；FamilyRecord 的 `belief_score` 升级为 `belief_by_parent: dict`；plan 改从树 frontier select；judge-stack 改名为 judge-evolve 并负责 Insert/Update/Prune + stagnation 计数。

**Tech Stack:** Python 3.10+, pydantic v2, typer, pytest。无新依赖。

**Source spec:** `docs/superpowers/specs/2026-04-25-search-tree-and-stagnation-design.md`

---

## File Structure

### M1 — schema 扩展（仅字段层）

| 操作 | 路径 | 责任 |
|---|---|---|
| Modify | `src/perf_agent/models/state.py` | `FamilyRecord.belief_by_parent`、`Budgets.stagnation_K_*`、`PatchRecord.parent_patch_id` |
| Modify | `src/perf_agent/models/patch.py` | `PatchMeta.parent_patch_id` |
| Modify | `src/perf_agent/models/plan.py` | `PatchSpec.parent_patch_id` |
| Modify | `src/perf_agent/tools/summarize.py` | `update_registries_from_judgment`：写 `belief_by_parent[parent_patch_id]` 而非 `belief_score`；`refresh_summary`：`best_family` 用 `max(belief_by_parent.values())` |
| Modify | `src/perf_agent/models/judgment.py` | `FamilyUpdate.parent_patch_id` 字段（与 patch 关联） |
| Create | `scripts/migrate_state_v2.py` | 一次性 migration：`belief_score → {"baseline": x}`；patch 缺失 `parent_patch_id` → `"baseline"` |
| Modify | `tests/conftest.py` 与各 fixture | 更新固定数据使其符合新 schema |
| Modify | `state/*.json` | 用 migration 脚本重置 |

### M2 — stagnation 计数器

| 操作 | 路径 | 责任 |
|---|---|---|
| Create | `src/perf_agent/models/stagnation.py` | `StagnationEntry` + `StagnationStore` |
| Create | `src/perf_agent/tools/search_tree.py` | 仅 stagnation 部分函数：`inc_stagnation` / `reset_stagnation` / `rebuild_stagnation` |
| Create | `src/perf_agent/cli/search_tree.py` | `inc-stagnation` / `reset-stagnation` / `rebuild-stagnation` 子命令 |
| Create | `tests/test_stagnation.py` | streak +1 / reset / rebuild 单测 |
| Modify | `.claude/agents/judge-stack.md` | 新增 case A/B/C 调用 stagnation 命令（暂不 prune） |

### M3 — search tree + 树形 selection + 改名

| 操作 | 路径 | 责任 |
|---|---|---|
| Create | `src/perf_agent/models/search_tree.py` | `TreeNode` + `SearchTree` |
| Modify | `src/perf_agent/tools/search_tree.py` | 增 `select` / `insert` / `update_v` / `prune` / `close` 函数 |
| Modify | `src/perf_agent/cli/search_tree.py` | 增对应子命令 |
| Create | `scripts/init_search_tree.py` | 从 `family_registry` 初始化 root frontier |
| Create | `tests/test_search_tree.py` | tree CRUD + select 排序 + prune/close 状态机 |
| Rename + Rewrite | `.claude/agents/judge-stack.md` → `.claude/agents/judge-evolve.md` | 增加 case prune 触发、close、tree-edit ops |
| Modify | `.claude/agents/plan.md` | Selection 改调 `select`；frontier 不足时先 Insert |
| Modify | `CLAUDE.md` | Subagent dispatch table + state machine 中 `judge-stack` → `judge-evolve` |

### M4 — stack 组装 parent-aware 约束

| 操作 | 路径 | 责任 |
|---|---|---|
| Modify | `src/perf_agent/tools/patch_stack.py` | dry-run 校验：parent 链顺序 |
| Modify | `tests/test_patch_stack.py` | 加 parent-chain 顺序校验测试 |
| Modify | `.claude/agents/judge-evolve.md` | stacking phase：候选池 + apply_order 约束 |

---

## M1 — 字段扩展 + 硬切换 schema

### Task 1.1: 给 `FamilyRecord` 加 `belief_by_parent`，删除 `belief_score`

**Files:**
- Modify: `src/perf_agent/models/state.py:31-44`
- Test: `tests/test_models_roundtrip.py:200-227`

- [ ] **Step 1: 写失败测试 — `belief_by_parent` 必须是 dict[str, float]**

修改 `tests/test_models_roundtrip.py` 中的 `test_state_models`，把 `FamilyRecord` 的 fixture 从

```python
"status": "promising", "belief_score": 0.6, "attempts": 0,
```

改为

```python
"status": "promising", "belief_by_parent": {"baseline": 0.6}, "attempts": 0,
```

并加一条新断言：

```python
assert fr.root["scalar_x"].belief_by_parent == {"baseline": 0.6}
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_models_roundtrip.py::test_state_models -v`
Expected: FAIL，提示 `Field required: belief_by_parent`（旧 `belief_score` 会被 pydantic 报 extra）。

- [ ] **Step 3: 修改 model**

`src/perf_agent/models/state.py` 中将：

```python
class FamilyRecord(BaseModel):
    family_id: str
    direction: Direction
    target_bottleneck: str
    target_region: str
    status: Literal["promising", "exhausted", "failed", "accepted"]
    belief_score: float
    attempts: int
    ...
```

替换为：

```python
class FamilyRecord(BaseModel):
    family_id: str
    direction: Direction
    target_bottleneck: str
    target_region: str
    status: Literal["promising", "exhausted", "failed", "accepted"]
    belief_by_parent: dict[str, float]   # parent_patch_id -> score, clamp [-1, 1]
    attempts: int
    accepted_partial_static: int
    accepted_partial_profiled: int
    accepted_final: int
    recent_failure_modes: list[str]
    next_policy: str
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_models_roundtrip.py::test_state_models -v`
Expected: PASS。

- [ ] **Step 5: 更新 `summarize.py` 里所有 `belief_score` 引用**

`src/perf_agent/tools/summarize.py` 中：

把 `update_registries_from_judgment` 函数体内的：

```python
family.belief_score = round(
    family.belief_score + judgment.family_update.belief_score_delta, 6,
)
```

替换为：

```python
parent = judgment.family_update.parent_patch_id
prior = family.belief_by_parent.get(parent, 0.0)
new_score = max(-1.0, min(1.0, prior + judgment.family_update.belief_score_delta))
family.belief_by_parent[parent] = round(new_score, 6)
```

把 `refresh_summary` 中的：

```python
best_family = max(fr.root.values(), key=lambda f: f.belief_score).family_id
```

替换为：

```python
def _max_belief(f):
    return max(f.belief_by_parent.values()) if f.belief_by_parent else -1.0
best_family = max(fr.root.values(), key=_max_belief).family_id
```

- [ ] **Step 6: 跑全部 model + summarize 测试**

Run: `pytest tests/test_models_roundtrip.py tests/test_summarize.py -v`
Expected: 可能仍失败（因为 `FamilyUpdate` 还没 `parent_patch_id`）—— 在下一任务修复。

- [ ] **Step 7: 提交**

```bash
git add src/perf_agent/models/state.py src/perf_agent/tools/summarize.py tests/test_models_roundtrip.py
git commit -m "refactor(state): FamilyRecord.belief_by_parent replaces belief_score"
```

---

### Task 1.2: 给 `FamilyUpdate` 加 `parent_patch_id`

**Files:**
- Modify: `src/perf_agent/models/judgment.py:7-11`
- Test: `tests/test_models_roundtrip.py:159-188`

- [ ] **Step 1: 写失败测试**

`tests/test_models_roundtrip.py` 中 `test_judgment_and_stack` 的 judgment fixture：

把：

```python
"family_update": {"family_id": "scalar_reduce_addr_calc_v1",
                  "belief_score_delta": 0.05, "next_policy": "profile_this_patch_before_stack"},
```

改为：

```python
"family_update": {"family_id": "scalar_reduce_addr_calc_v1",
                  "parent_patch_id": "baseline",
                  "belief_score_delta": 0.05, "next_policy": "profile_this_patch_before_stack"},
```

加断言：

```python
assert j.family_update.parent_patch_id == "baseline"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_models_roundtrip.py::test_judgment_and_stack -v`
Expected: FAIL，`parent_patch_id` 字段未识别。

- [ ] **Step 3: 修改 model**

`src/perf_agent/models/judgment.py` 中：

```python
class FamilyUpdate(BaseModel):
    family_id: str
    parent_patch_id: str
    belief_score_delta: float
    next_policy: str
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_models_roundtrip.py::test_judgment_and_stack tests/test_summarize.py -v`
Expected: PASS（summarize 测试已在 Task 1.1 适配）。如失败检查 `test_summarize.py` 是否需要在判 fixture 里也加 `parent_patch_id`。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/models/judgment.py tests/test_models_roundtrip.py tests/test_summarize.py
git commit -m "feat(judgment): FamilyUpdate.parent_patch_id binds belief delta to context"
```

---

### Task 1.3: 给 `PatchRecord` / `PatchMeta` / `PatchSpec` 加 `parent_patch_id`

**Files:**
- Modify: `src/perf_agent/models/state.py:50-65`
- Modify: `src/perf_agent/models/patch.py:9-21`
- Modify: `src/perf_agent/models/plan.py:19-28`
- Test: `tests/test_models_roundtrip.py:59-118`

- [ ] **Step 1: 写失败测试 — PatchSpec 必须带 `parent_patch_id`**

修改 `test_plan_roundtrip_and_validators` 的 `patch_specs[0]` fixture：

把：

```python
"patch_id": "patch_001",
"family_id": "scalar_reduce_addr_calc_v1",
```

改为：

```python
"patch_id": "patch_001",
"parent_patch_id": "baseline",
"family_id": "scalar_reduce_addr_calc_v1",
```

加断言：

```python
assert p.patch_specs[0].parent_patch_id == "baseline"
```

修改 `test_patch_meta_and_rewrite_summary` 的 PatchMeta 构造，新加 `parent_patch_id="baseline"` 参数。

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_models_roundtrip.py::test_plan_roundtrip_and_validators tests/test_models_roundtrip.py::test_patch_meta_and_rewrite_summary -v`
Expected: FAIL。

- [ ] **Step 3: 修改三个 model 文件**

`src/perf_agent/models/state.py` `PatchRecord`：

```python
class PatchRecord(BaseModel):
    patch_id: str
    parent_patch_id: str
    direction: Direction
    family_id: str
    status: PatchStatus
    base_commit: str
    target_region: str
    action: str
    target_metric: str
    touch_fingerprint: list[str]
    dependencies: list[str]
    conflicts_with: list[str]
    composability: Literal["low", "medium", "high", "unknown"]
    metrics: dict[str, float | int]
    side_effects: dict[str, str]
    artifacts: dict[str, str]
```

`src/perf_agent/models/patch.py` `PatchMeta`：

```python
class PatchMeta(BaseModel):
    patch_id: str
    parent_patch_id: str
    direction: Direction
    family_id: str
    action: str
    target_region: str
    target_metric: str
    files_touched: list[str]
    touch_fingerprint: list[str]
    dependencies: list[str]
    conflicts_with: list[str]
    composability: RiskLevel
    risk: RiskLevel
```

`src/perf_agent/models/plan.py` `PatchSpec`：

```python
class PatchSpec(BaseModel):
    patch_id: str
    parent_patch_id: str
    family_id: str
    direction: Direction
    action: str
    target_region: str
    target_metric: str
    source_locations: list[SourceLocation]
    constraints: list[str]
    expected_effect: dict[str, float]
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_models_roundtrip.py -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/models/state.py src/perf_agent/models/patch.py src/perf_agent/models/plan.py tests/test_models_roundtrip.py
git commit -m "feat(patch): parent_patch_id on PatchRecord/PatchMeta/PatchSpec"
```

---

### Task 1.4: `Budgets` 增 `stagnation_K_rewrite` / `stagnation_K_perf`

**Files:**
- Modify: `src/perf_agent/models/state.py:13-18`
- Test: `tests/test_models_roundtrip.py:200-210`

- [ ] **Step 1: 写失败测试**

`tests/test_models_roundtrip.py::test_state_models` 中 RunState fixture 的 `budgets`：

把：

```python
"budgets": {"max_patches_per_epoch": 4, "max_profile_runs_per_epoch": 2,
            "max_stack_trials_per_epoch": 2, "max_failed_rewrites_per_family": 3},
```

改为：

```python
"budgets": {"max_patches_per_epoch": 4, "max_profile_runs_per_epoch": 2,
            "max_stack_trials_per_epoch": 2, "max_failed_rewrites_per_family": 3,
            "stagnation_K_rewrite": 3, "stagnation_K_perf": 5},
```

加断言：

```python
assert rs.budgets.stagnation_K_rewrite == 3
assert rs.budgets.stagnation_K_perf == 5
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_models_roundtrip.py::test_state_models -v`
Expected: FAIL。

- [ ] **Step 3: 修改 model**

`src/perf_agent/models/state.py` `Budgets`：

```python
class Budgets(BaseModel):
    max_patches_per_epoch: int
    max_profile_runs_per_epoch: int
    max_stack_trials_per_epoch: int
    max_failed_rewrites_per_family: int
    stagnation_K_rewrite: int = 3
    stagnation_K_perf: int = 5
```

注意 `= 3` / `= 5` 是 default，使老 RunState（缺这两字段）也能解析；但 migration 脚本（Task 1.5）仍会显式写入。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_models_roundtrip.py::test_state_models -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/models/state.py tests/test_models_roundtrip.py
git commit -m "feat(budgets): stagnation_K_rewrite/perf with sensible defaults"
```

---

### Task 1.5: 写一次性 migration 脚本 `scripts/migrate_state_v2.py`

**Files:**
- Create: `scripts/migrate_state_v2.py`
- Test: `tests/test_migrate_state_v2.py`（新建）

- [ ] **Step 1: 写失败测试**

新建 `tests/test_migrate_state_v2.py`：

```python
"""Test scripts/migrate_state_v2.py one-shot migration."""
import json
from pathlib import Path

from perf_agent.models.state import FamilyRegistry, PatchRegistry, RunState


def _write(p: Path, data: dict):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2))


def test_migrate_state_v2(tmp_path, monkeypatch):
    state_dir = tmp_path / "state"
    _write(state_dir / "family_registry.json", {
        "fam_a": {"family_id": "fam_a", "direction": "scalar",
                  "target_bottleneck": "x", "target_region": "y",
                  "status": "promising", "belief_score": 0.42, "attempts": 1,
                  "accepted_partial_static": 0, "accepted_partial_profiled": 0,
                  "accepted_final": 0, "recent_failure_modes": [], "next_policy": "n"},
    })
    _write(state_dir / "patch_registry.json", {
        "p_a": {"patch_id": "p_a", "direction": "scalar", "family_id": "fam_a",
                "status": "validated_local", "base_commit": "abc", "target_region": "y",
                "action": "x", "target_metric": "m", "touch_fingerprint": [], "dependencies": [],
                "conflicts_with": [], "composability": "high", "metrics": {}, "side_effects": {},
                "artifacts": {}},
    })
    _write(state_dir / "run_state.json", {
        "task_id": "t", "phase": "planning", "epoch_id": 0, "baseline_commit": "abc",
        "enabled_directions": ["scalar"], "current_direction": "scalar", "next_tasks": [],
        "budgets": {"max_patches_per_epoch": 4, "max_profile_runs_per_epoch": 2,
                    "max_stack_trials_per_epoch": 2, "max_failed_rewrites_per_family": 3},
    })

    import subprocess, sys
    res = subprocess.run([sys.executable, "scripts/migrate_state_v2.py",
                          "--state-dir", str(state_dir)],
                         capture_output=True, text=True, check=True)
    assert "migrated" in res.stdout

    fr = FamilyRegistry.model_validate(json.loads((state_dir / "family_registry.json").read_text()))
    assert fr.root["fam_a"].belief_by_parent == {"baseline": 0.42}

    pr = PatchRegistry.model_validate(json.loads((state_dir / "patch_registry.json").read_text()))
    assert pr.root["p_a"].parent_patch_id == "baseline"

    rs = RunState.model_validate(json.loads((state_dir / "run_state.json").read_text()))
    assert rs.budgets.stagnation_K_rewrite == 3
    assert rs.budgets.stagnation_K_perf == 5

    backups = list(state_dir.parent.glob("state.backup_*"))
    assert len(backups) == 1
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_migrate_state_v2.py -v`
Expected: FAIL（脚本不存在）。

- [ ] **Step 3: 写 migration 脚本**

新建 `scripts/migrate_state_v2.py`：

```python
"""One-shot migration: state schema v1 -> v2.

v2 adds:
- FamilyRecord.belief_by_parent (dict)  ← from belief_score (scalar)
- PatchRecord.parent_patch_id (= "baseline" if missing)
- Budgets.stagnation_K_rewrite / stagnation_K_perf (= 3 / 5 if missing)

Backs up state/ to state.backup_<ts>/ before mutating.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path


def _migrate_family_registry(data: dict) -> dict:
    for fam in data.values():
        if "belief_score" in fam and "belief_by_parent" not in fam:
            fam["belief_by_parent"] = {"baseline": fam.pop("belief_score")}
    return data


def _migrate_patch_registry(data: dict) -> dict:
    for patch in data.values():
        if "parent_patch_id" not in patch:
            patch["parent_patch_id"] = "baseline"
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_migrate_state_v2.py -v`
Expected: PASS。

- [ ] **Step 5: 在真实 `state/` 上跑一次**

```bash
python scripts/migrate_state_v2.py --state-dir state
```

Expected stdout: `backed up state -> state.backup_<ts>` 后跟 `migrated: ['family_registry.json', 'patch_registry.json', 'run_state.json']`。

随后用新 model 校验：

```bash
python -c "import json; from perf_agent.models.state import FamilyRegistry, PatchRegistry, RunState; \
FamilyRegistry.model_validate(json.load(open('state/family_registry.json'))); \
PatchRegistry.model_validate(json.load(open('state/patch_registry.json'))); \
RunState.model_validate(json.load(open('state/run_state.json'))); \
print('ok')"
```

Expected: `ok`。

- [ ] **Step 6: 提交**

```bash
git add scripts/migrate_state_v2.py tests/test_migrate_state_v2.py state/family_registry.json state/patch_registry.json state/run_state.json
git commit -m "feat(scripts): migrate_state_v2 + apply to state/"
```

注：`state.backup_*/` 目录加进 `.gitignore`：

```bash
echo "state.backup_*/" >> .gitignore
git add .gitignore && git commit -m "chore: ignore state.backup_* migration backups"
```

---

### Task 1.6: 修复 `tests/test_end_to_end_epoch.py` 与其它 fixture 的 schema 漂移

**Files:**
- Modify: `tests/test_end_to_end_epoch.py`（与所有 fixture 文件）
- Modify: `tests/test_summarize.py`
- Modify: `tests/test_patch_stack.py`

- [ ] **Step 1: 跑全套测试看哪些坏了**

Run: `pytest -x`
记下所有 `ValidationError` 涉及的 fixture 文件路径。

- [ ] **Step 2: 逐一更新 fixture**

每个失败 fixture 按以下规则修：
- `belief_score: x` → `belief_by_parent: {"baseline": x}`
- `PatchRecord` / `PatchMeta` / `PatchSpec` 加 `"parent_patch_id": "baseline"`
- `FamilyUpdate`（judgment）加 `"parent_patch_id": "baseline"`

逐文件写入修复（不要批量 sed，避免误改注释）。

- [ ] **Step 3: 跑全套测试**

Run: `pytest`
Expected: 全绿。

- [ ] **Step 4: 提交**

```bash
git add tests/
git commit -m "test: update fixtures to v2 schema (parent_patch_id, belief_by_parent)"
```

---

## M2 — stagnation 计数器

### Task 2.1: 新增 `StagnationEntry` / `StagnationStore` model

**Files:**
- Create: `src/perf_agent/models/stagnation.py`
- Test: `tests/test_stagnation.py`（新建）

- [ ] **Step 1: 写失败测试**

新建 `tests/test_stagnation.py`：

```python
"""Tests for StagnationStore model and search_tree CLI stagnation ops."""
import json

from perf_agent.models.stagnation import StagnationEntry, StagnationStore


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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_stagnation.py -v`
Expected: FAIL，模块不存在。

- [ ] **Step 3: 写 model**

新建 `src/perf_agent/models/stagnation.py`：

```python
"""Per (family_id, parent_patch_id) stagnation counters."""
from pydantic import BaseModel, RootModel


class StagnationEntry(BaseModel):
    rewrite_fail_streak: int = 0
    perf_no_best_streak: int = 0
    best_J_so_far: float = 0.0
    last_round: int = 0


class StagnationStore(RootModel[dict[str, StagnationEntry]]):
    """Key format: f"{family_id}::{parent_patch_id}"."""
    pass
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_stagnation.py -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/models/stagnation.py tests/test_stagnation.py
git commit -m "feat(models): StagnationStore for (family,parent) streaks"
```

---

### Task 2.2: `tools/search_tree.py` 的 stagnation 函数

**Files:**
- Create: `src/perf_agent/tools/search_tree.py`
- Test: `tests/test_stagnation.py`（追加）

注：本 task 仅写 stagnation 部分函数，tree 部分留 M3。

- [ ] **Step 1: 写失败测试 — `inc_stagnation` + `reset_stagnation`**

在 `tests/test_stagnation.py` 末尾追加：

```python
from pathlib import Path

from perf_agent.tools.search_tree import inc_stagnation, reset_stagnation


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

    # First eval: J=10, becomes best_J_so_far via reset (case C).
    reset_stagnation(store_path=store, family_id="fam_a",
                     parent_patch_id="baseline", J=10.0, round_n=1)
    # Next eval: J=8 ≤ 10 → perf_no_best_streak +1.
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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_stagnation.py -v`
Expected: FAIL，`tools.search_tree` 模块不存在。

- [ ] **Step 3: 写工具函数**

新建 `src/perf_agent/tools/search_tree.py`：

```python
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_stagnation.py -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/tools/search_tree.py tests/test_stagnation.py
git commit -m "feat(tools): inc/reset stagnation primitives"
```

---

### Task 2.3: `rebuild-stagnation` —— 从 patch_registry + judgments 重建

**Files:**
- Modify: `src/perf_agent/tools/search_tree.py`（追加 `rebuild_stagnation` 函数）
- Test: `tests/test_stagnation.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `tests/test_stagnation.py` 末尾追加：

```python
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
    # p_1 rejected with rewrite_fail-type reasoning
    (artifacts / "p_1_judgment.json").write_text(json.dumps({
        "patch_id": "p_1", "status": "rejected",
        "reasoning": {"compile_pass": False, "correctness_pass": False,
                      "target_metric_improved": False, "profiled": False,
                      "perf_non_regressive": False, "composable": False},
        "family_update": {"family_id": "fam_a", "parent_patch_id": "baseline",
                          "belief_score_delta": -0.1, "next_policy": "x"},
        "recommendations": [],
    }))
    # p_2 accepted -> reset with J = perf_delta_pct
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
    # After p_1 fail then p_2 accept: streak reset, best_J_so_far = 1.5
    e = data["fam_a::baseline"]
    assert e["rewrite_fail_streak"] == 0
    assert e["best_J_so_far"] == 1.5
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_stagnation.py::test_rebuild_from_judgments -v`
Expected: FAIL，`rebuild_stagnation` 不存在。

- [ ] **Step 3: 实现 `rebuild_stagnation`**

在 `src/perf_agent/tools/search_tree.py` 末尾追加：

```python
def rebuild_stagnation(*, state_dir: Path, store_path: Path) -> dict:
    """Replay history: walk patch_registry in deterministic order, applying
    each patch's judgment as if it had just happened. The "round_n" is the
    enumeration index — its absolute value does not matter for correctness,
    only the relative ordering of streaks vs resets does.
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

        if j.status == "rejected" and not j.reasoning.get("compile_pass", True):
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_stagnation.py -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/tools/search_tree.py tests/test_stagnation.py
git commit -m "feat(tools): rebuild_stagnation replays patch history"
```

---

### Task 2.4: CLI wrapper `cli/search_tree.py` 暴露 stagnation 子命令

**Files:**
- Create: `src/perf_agent/cli/search_tree.py`
- Test: `tests/test_stagnation.py`（追加 CLI 调用测试）

- [ ] **Step 1: 写失败测试**

在 `tests/test_stagnation.py` 末尾追加：

```python
import subprocess
import sys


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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_stagnation.py::test_cli_inc_stagnation -v`
Expected: FAIL，CLI 模块不存在。

- [ ] **Step 3: 写 CLI**

新建 `src/perf_agent/cli/search_tree.py`：

```python
"""CLI: search_tree (stagnation portion in M2; tree ops in M3)."""
from __future__ import annotations

import json
from pathlib import Path

import typer

from perf_agent.tools.search_tree import (
    inc_stagnation,
    rebuild_stagnation,
    reset_stagnation,
)

app = typer.Typer(no_args_is_help=True)


@app.command("inc-stagnation")
def cmd_inc_stagnation(
    store: Path = typer.Option(Path("state/stagnation.json"), "--store"),  # noqa: B008
    kind: str = typer.Option(..., "--kind"),
    family: str = typer.Option(..., "--family"),
    parent: str = typer.Option(..., "--parent"),
    k_rewrite: int = typer.Option(..., "--K-rewrite"),
    k_perf: int = typer.Option(..., "--K-perf"),
    round_n: int = typer.Option(..., "--round"),
    J: float | None = typer.Option(None, "--J"),  # noqa: B008
) -> None:
    res = inc_stagnation(store_path=store, kind=kind,  # type: ignore[arg-type]
                         family_id=family, parent_patch_id=parent,
                         K_rewrite=k_rewrite, K_perf=k_perf,
                         round_n=round_n, J=J)
    typer.echo(json.dumps(res))


@app.command("reset-stagnation")
def cmd_reset(
    store: Path = typer.Option(Path("state/stagnation.json"), "--store"),  # noqa: B008
    family: str = typer.Option(..., "--family"),
    parent: str = typer.Option(..., "--parent"),
    J: float = typer.Option(..., "--J"),
    round_n: int = typer.Option(..., "--round"),
) -> None:
    res = reset_stagnation(store_path=store, family_id=family,
                           parent_patch_id=parent, J=J, round_n=round_n)
    typer.echo(json.dumps(res))


@app.command("rebuild-stagnation")
def cmd_rebuild(
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),  # noqa: B008
    store: Path = typer.Option(Path("state/stagnation.json"), "--store"),  # noqa: B008
) -> None:
    res = rebuild_stagnation(state_dir=state_dir, store_path=store)
    typer.echo(json.dumps(res))


if __name__ == "__main__":
    app()
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_stagnation.py::test_cli_inc_stagnation -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/cli/search_tree.py tests/test_stagnation.py
git commit -m "feat(cli): search_tree subcommands for stagnation ops"
```

---

### Task 2.5: 改 `judge-stack.md` —— 在判 Judgment 后追加 stagnation 调用（暂不 prune）

**Files:**
- Modify: `.claude/agents/judge-stack.md`

注：此 task 不动改名（M3 才改），只把 stagnation 调用插入。

- [ ] **Step 1: 在"Required judging steps"之后追加新 section**

在 `.claude/agents/judge-stack.md` 中，紧跟 step 5 (`Bash: python tools/summarize_results.py ...`) 之后插入：

````markdown
### Stagnation 计数（M2 引入）

紧接 step 5 后执行，根据 eval_result + rewrite_summary 选 case：

**case A — `rewrite_summary.status == "failed_safely"`**

```
Bash: python -m perf_agent.cli.search_tree inc-stagnation \
  --store state/stagnation.json \
  --kind rewrite_fail \
  --family <family_id> --parent <parent_patch_id> \
  --K-rewrite <budgets.stagnation_K_rewrite> \
  --K-perf <budgets.stagnation_K_perf> \
  --round <run_state.epoch_id 当作 round_n 的占位即可>
```

记录 stdout 的 `should_prune`（M3 才用，本版仅记录）。

**case B — eval 通过且 J ≤ best_J_so_far**

`J` 取 `eval_result.performance.delta_pct` 的负数（improvement = -delta_pct，越大越好），或者直接采用 `target_metric.static_delta_pct` 取反的"提升量"。当前版本统一用 `-eval_result.performance.delta_pct`。

```
Bash: python -m perf_agent.cli.search_tree inc-stagnation \
  --store state/stagnation.json \
  --kind perf_no_best \
  --family <f> --parent <p> --J <J> \
  --K-rewrite ... --K-perf ... --round ...
```

`best_J_so_far` 从 `state/stagnation.json[<family>::<parent>].best_J_so_far` 读出（不存在按 0 处理）。

**case C — eval 通过且 J > best_J_so_far**

```
Bash: python -m perf_agent.cli.search_tree reset-stagnation \
  --store state/stagnation.json \
  --family <f> --parent <p> --J <J> --round ...
```

——本 milestone（M2）**不要**把 `should_prune=true` 的结果用于实际剪枝。Tree Insert/Update/Prune 在 M3 引入。
````

- [ ] **Step 2: 提交**

```bash
git add .claude/agents/judge-stack.md
git commit -m "docs(agent): judge-stack records stagnation streaks (M2, no prune yet)"
```

---

## M3 — search_tree.json + 树形 selection + 改名

### Task 3.1: 新增 `TreeNode` / `SearchTree` model

**Files:**
- Create: `src/perf_agent/models/search_tree.py`
- Test: `tests/test_search_tree.py`（新建）

- [ ] **Step 1: 写失败测试**

新建 `tests/test_search_tree.py`：

```python
"""Tests for SearchTree model + search_tree CLI tree ops."""
import json

from perf_agent.models.search_tree import SearchTree, TreeNode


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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_search_tree.py -v`
Expected: FAIL，模块不存在。

- [ ] **Step 3: 写 model**

新建 `src/perf_agent/models/search_tree.py`：

```python
"""Tree-structured search state mirroring K-Search §3.3."""
from typing import Literal

from pydantic import BaseModel, Field


class TreeNode(BaseModel):
    node_id: str                              # "<family_id>::<parent_patch_id>"
    family_id: str
    parent_patch_id: str                      # "baseline" for root children
    kind: Literal["open", "closed"]
    intent: str                               # natural-language δ
    V: float = Field(ge=0.0, le=1.0)
    children: list[str] = []                  # list of node_id
    closed_patches: list[str] = []            # non-empty only when kind == "closed"
    created_round: int
    last_updated_round: int


class SearchTree(BaseModel):
    root: str = "root"
    nodes: dict[str, TreeNode]
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_search_tree.py -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/models/search_tree.py tests/test_search_tree.py
git commit -m "feat(models): SearchTree/TreeNode for (family,parent) search state"
```

---

### Task 3.2: tree 的 `insert` / `update_v` / `prune` / `close` 函数

**Files:**
- Modify: `src/perf_agent/tools/search_tree.py`（追加）
- Modify: `tests/test_search_tree.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `tests/test_search_tree.py` 追加：

```python
from pathlib import Path

from perf_agent.tools.search_tree import (
    close_node, insert_node, prune_node, update_v,
)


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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_search_tree.py -v`
Expected: FAIL，函数不存在。

- [ ] **Step 3: 实现函数**

在 `src/perf_agent/tools/search_tree.py` 末尾追加：

```python
from perf_agent.models.search_tree import SearchTree, TreeNode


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
    # Remove from parent's children list.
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_search_tree.py -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/tools/search_tree.py tests/test_search_tree.py
git commit -m "feat(tools): tree insert/update_v/prune/close"
```

---

### Task 3.3: `select` —— 从 frontier 按 V 取 top-N，过滤 streak ≥ K

**Files:**
- Modify: `src/perf_agent/tools/search_tree.py`（追加 `select_frontier`）
- Modify: `tests/test_search_tree.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `tests/test_search_tree.py` 追加：

```python
from perf_agent.tools.search_tree import select_frontier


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
    # fam_a is stagnated (streak >= K_rewrite) → excluded.
    assert picked == []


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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_search_tree.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现 `select_frontier`**

在 `src/perf_agent/tools/search_tree.py` 末尾追加：

```python
def select_frontier(
    *,
    tree_path: Path,
    stagnation_path: Path,
    K_rewrite: int,
    K_perf: int,
    top_n: int,
) -> list[dict]:
    tree = _load_tree(tree_path)
    store = _load_store(stagnation_path)

    candidates = []
    for node in tree.nodes.values():
        if node.kind != "open":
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_search_tree.py -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/tools/search_tree.py tests/test_search_tree.py
git commit -m "feat(tools): select_frontier filters by V and stagnation streaks"
```

---

### Task 3.4: CLI 追加 `insert` / `update` / `prune` / `close` / `select` 子命令

**Files:**
- Modify: `src/perf_agent/cli/search_tree.py`
- Modify: `tests/test_search_tree.py`（追加 CLI 测试）

- [ ] **Step 1: 写失败测试**

在 `tests/test_search_tree.py` 追加：

```python
import subprocess
import sys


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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_search_tree.py::test_cli_insert_and_select -v`
Expected: FAIL。

- [ ] **Step 3: 扩展 CLI**

在 `src/perf_agent/cli/search_tree.py` 末尾（`if __name__` 之前）追加：

```python
from perf_agent.tools.search_tree import (
    close_node, insert_node, prune_node, select_frontier, update_v,
)


@app.command("insert")
def cmd_insert(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    parent_node: str = typer.Option(..., "--parent-node"),
    family: str = typer.Option(..., "--family"),
    parent: str = typer.Option(..., "--parent"),
    intent: str = typer.Option(..., "--intent"),
    V: float = typer.Option(..., "--V"),
    round_n: int = typer.Option(..., "--round"),
) -> None:
    res = insert_node(tree_path=tree, parent_node_id=parent_node,
                      family_id=family, parent_patch_id=parent,
                      intent=intent, V=V, round_n=round_n)
    typer.echo(json.dumps(res))
    if not res.get("ok"):
        raise typer.Exit(code=1)


@app.command("update")
def cmd_update(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    node: str = typer.Option(..., "--node"),
    V: float = typer.Option(..., "--V"),
    round_n: int = typer.Option(..., "--round"),
) -> None:
    res = update_v(tree_path=tree, node_id=node, V=V, round_n=round_n)
    typer.echo(json.dumps(res))
    if not res.get("ok"):
        raise typer.Exit(code=1)


@app.command("prune")
def cmd_prune(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    node: str = typer.Option(..., "--node"),
    reason: str = typer.Option(..., "--reason"),
) -> None:
    res = prune_node(tree_path=tree, node_id=node, reason=reason)
    typer.echo(json.dumps(res))
    if not res.get("ok"):
        raise typer.Exit(code=1)


@app.command("close")
def cmd_close(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    node: str = typer.Option(..., "--node"),
    patch_id: str = typer.Option(..., "--patch-id"),
    J: float = typer.Option(..., "--J"),
) -> None:
    res = close_node(tree_path=tree, node_id=node, patch_id=patch_id, J=J)
    typer.echo(json.dumps(res))
    if not res.get("ok"):
        raise typer.Exit(code=1)


@app.command("select")
def cmd_select(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    stagnation: Path = typer.Option(Path("state/stagnation.json"), "--stagnation"),  # noqa: B008
    k_rewrite: int = typer.Option(..., "--K-rewrite"),
    k_perf: int = typer.Option(..., "--K-perf"),
    top: int = typer.Option(..., "--top"),
) -> None:
    res = select_frontier(tree_path=tree, stagnation_path=stagnation,
                          K_rewrite=k_rewrite, K_perf=k_perf, top_n=top)
    typer.echo(json.dumps(res))
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_search_tree.py -v`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/perf_agent/cli/search_tree.py tests/test_search_tree.py
git commit -m "feat(cli): insert/update/prune/close/select subcommands"
```

---

### Task 3.5: 引导脚本 `scripts/init_search_tree.py`

**Files:**
- Create: `scripts/init_search_tree.py`
- Test: `tests/test_search_tree.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `tests/test_search_tree.py` 追加：

```python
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
    # fam_a (promising) becomes open frontier; fam_b (exhausted) does NOT.
    assert "fam_a::baseline" in data["nodes"]
    assert data["nodes"]["fam_a::baseline"]["kind"] == "open"
    assert "fam_b::baseline" not in data["nodes"]
    assert data["nodes"]["root"]["children"] == ["fam_a::baseline"]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_search_tree.py::test_init_search_tree_from_family_registry -v`
Expected: FAIL。

- [ ] **Step 3: 写脚本**

新建 `scripts/init_search_tree.py`：

```python
"""Bootstrap state/search_tree.json from state/family_registry.json.

Root already exists as a closed sentinel with parent_patch_id='baseline'.
Each 'promising' family produces one open frontier node at (family, baseline).
V defaults to the max belief_by_parent, clamped to [0, 1].
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from perf_agent.models.state import FamilyRegistry
from perf_agent.tools.search_tree import _atomic_write_json, insert_node


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--state-dir", type=Path, default=Path("state"))
    args = p.parse_args()

    tree_path = args.state_dir / "search_tree.json"
    # Seed with a bare root.
    _atomic_write_json(tree_path, {
        "root": "root",
        "nodes": {
            "root": {"node_id": "root", "family_id": "_root_",
                     "parent_patch_id": "baseline", "kind": "closed",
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
                          family_id=fam.family_id, parent_patch_id="baseline",
                          intent=fam.next_policy[:80] or "seed", V=V,
                          round_n=0)
        if res.get("ok"):
            inserted += 1

    print(f"inserted {inserted} frontier node(s) into {tree_path}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_search_tree.py -v`
Expected: PASS。

- [ ] **Step 5: 在真实 state/ 跑一次**

```bash
python scripts/init_search_tree.py --state-dir state
cat state/search_tree.json | python -m json.tool | head -30
```

Expected: 看到 root + 至少一个 `scalar_cache_aic_offset_v1::baseline`（唯一 promising）的 open 节点。

- [ ] **Step 6: 提交**

```bash
git add scripts/init_search_tree.py tests/test_search_tree.py state/search_tree.json
git commit -m "feat(scripts): init_search_tree seeds frontier from family_registry"
```

---

### Task 3.6: 改 `.claude/agents/plan.md`

**Files:**
- Modify: `.claude/agents/plan.md`

- [ ] **Step 1: 通读当前 plan.md**

Read: `.claude/agents/plan.md` 全文，找出"Selection"段落的位置。

- [ ] **Step 2: 替换 Selection 段**

找到描述 family selection 的现有步骤，替换为：

````markdown
## Selection — 从 Search Tree 的 frontier 取 top-N

Plan **不得**基于 family_registry.belief_by_parent 自行决定 direction。Selection 必须：

1. Read `state/run_state.json` 取 `budgets.max_patches_per_epoch`、`stagnation_K_rewrite`、`stagnation_K_perf`。

2. Bash:
   ```
   python -m perf_agent.cli.search_tree select \
     --tree state/search_tree.json \
     --stagnation state/stagnation.json \
     --K-rewrite <K_rewrite> --K-perf <K_perf> \
     --top <max_patches_per_epoch>
   ```

3. 解析 stdout 的 JSON 列表；**若列表长度 < top**：先走 frontier 扩展——基于 `state/summary_latest.json` 与 diagnosis 的 active regions，产生 1~3 个新的 high-level intent，对每个 intent Bash:
   ```
   python -m perf_agent.cli.search_tree insert \
     --tree state/search_tree.json \
     --parent-node root \
     --family <new_family_id> --parent baseline \
     --intent "<δ>" --V <0.5~0.9> \
     --round <epoch_id>
   ```
   然后重新 `select`。仍不足 N 时，按实际可用数量 propose。

4. 对每个入选 open 节点生成一个 PatchSpec：
   - `family_id` = 节点的 family_id
   - `parent_patch_id` = 节点的 parent_patch_id
   - `action` / `target_region` / `source_locations` 等由 LLM 基于 diagnosis + intent 文本实例化
   - **PatchSpec.parent_patch_id 字段不可省略**。

## Hard rules (新增)

- 不得直接 Edit `state/search_tree.json`。所有 Insert 通过 CLI。
- 不得在 PatchSpec 中遗漏 `parent_patch_id`。
````

- [ ] **Step 3: 提交**

```bash
git add .claude/agents/plan.md
git commit -m "docs(agent): plan selects from search_tree frontier via CLI"
```

---

### Task 3.7: 改名 `judge-stack.md` → `judge-evolve.md` + 增补 tree-edit 段

**Files:**
- Rename + Modify: `.claude/agents/judge-stack.md` → `.claude/agents/judge-evolve.md`

- [ ] **Step 1: 重命名文件**

```bash
git mv .claude/agents/judge-stack.md .claude/agents/judge-evolve.md
```

- [ ] **Step 2: 改 frontmatter**

编辑 `.claude/agents/judge-evolve.md` 顶部 frontmatter：

从：
```yaml
name: judge-stack
description: Judge patch status from eval+profile evidence, update registries atomically, and build patch stacks when partial patches can compose. Dispatch when there is an unjudged eval_result.
```

改为：
```yaml
name: judge-evolve
description: Judge patch status, evolve the SearchTree (Insert/Update/Prune + stagnation), and build patch stacks in the stacking phase. Dispatch when there is an unjudged eval_result or at epoch-end stacking.
```

把 `# Judge+Stack Agent` 改为 `# Judge+Evolve Agent`。

- [ ] **Step 3: 把 M2 的 stagnation 段改为调用 prune**

定位 M2 引入的"Stagnation 计数"section，把 "**本 milestone（M2）不要**把 `should_prune=true` 的结果用于实际剪枝" 那段删除，改为：

````markdown
当 stdout 的 `should_prune == true` 时，立即调用：

```
Bash: python -m perf_agent.cli.search_tree prune \
  --tree state/search_tree.json \
  --node <family_id>::<parent_patch_id> \
  --reason "<rewrite_fail_streak | perf_no_best_streak> >= K"
```
````

- [ ] **Step 4: 追加 close + tree-edit 段**

在 case C (`reset-stagnation`) 的调用之后追加：

````markdown
**case C 后紧接 close 节点：**

```
Bash: python -m perf_agent.cli.search_tree close \
  --tree state/search_tree.json \
  --node <family_id>::<parent_patch_id> \
  --patch-id <patch_id> --J <J>
```

**Tree-edit ops (仅 case C 或 LLM 主动判定):**

1. Insert: 基于本轮 closed 节点，由 LLM 判断"在 `patch_id` 之上还应尝试哪些 intent δ"。对每个建议:
   ```
   Bash: python -m perf_agent.cli.search_tree insert \
     --tree state/search_tree.json \
     --parent-node <closed_node_id> \
     --family <new_family_id> --parent <patch_id> \
     --intent "<δ>" --V <0.1..0.9> \
     --round <round>
   ```
   注意：子 open 节点的 `parent` **不是** `parent_node_id`，而是刚 close 的节点挂的 `patch_id`。这让同一 family 可以在不同 parent 下独立存在。

2. Update: 对 frontier 上其它 open 节点，若本轮新证据改变了信念，逐个调 `update --node <id> --V <new>`。

3. Prune: 主动剪除 LLM 判定为死路的 open 节点（独立于 stagnation 触发）。

**Hard rules (新增):**

- 不得手写 `search_tree.json` / `stagnation.json`。所有变更走 CLI。
- 即使认为某 family "无救"，不得直接改 `family_registry.status='exhausted'`，只能 prune 该 family 的所有 open 节点。
````

- [ ] **Step 5: 更新 CLAUDE.md**

编辑 `CLAUDE.md`：

- Subagent Dispatch Table 中的 `judge-stack` → `judge-evolve`
- 状态机伪代码中所有 `dispatch judge-stack` → `dispatch judge-evolve`
- "V1 has no `StackTask` packet type" 那段仍然保留，只是 agent 名称替换。

- [ ] **Step 6: 提交**

```bash
git add .claude/agents/judge-evolve.md CLAUDE.md
git commit -m "refactor(agent): judge-stack -> judge-evolve; prune + close + tree-edit"
```

---

### Task 3.8: 端到端 smoke（plan select → rewrite → judge-evolve 完整链）

**Files:**
- Modify: `tests/test_end_to_end_epoch.py`

- [ ] **Step 1: 在 end-to-end fixture 中新增一个 assertion**

找 `tests/test_end_to_end_epoch.py`，在运行完一个 epoch 后追加：

```python
# M3 invariants.
assert (state_dir / "search_tree.json").is_file()
assert (state_dir / "stagnation.json").is_file()
tree = json.loads((state_dir / "search_tree.json").read_text())
assert "root" in tree["nodes"]
```

- [ ] **Step 2: 跑 e2e 测试**

Run: `pytest tests/test_end_to_end_epoch.py -v`
Expected: PASS。若 fixture 还没模拟真实 CLI 调用路径，可跳过此 assertion（用 `pytest.skip`），但不要静默删除。

- [ ] **Step 3: 提交**

```bash
git add tests/test_end_to_end_epoch.py
git commit -m "test(e2e): assert search_tree and stagnation files materialized per epoch"
```

---

## M4 — stack 组装 parent-aware 约束

### Task 4.1: `apply_stack` dry-run 增 parent 链顺序校验

**Files:**
- Modify: `src/perf_agent/tools/patch_stack.py`
- Modify: `tests/test_patch_stack.py`

- [ ] **Step 1: 写失败测试**

在 `tests/test_patch_stack.py` 追加：

```python
def test_apply_stack_rejects_inverted_parent_order(tmp_path):
    """If patch B.parent_patch_id == A.patch_id, stack.apply_order must put A first."""
    import json
    from pathlib import Path
    from perf_agent.tools.patch_stack import apply_stack

    # minimal worktree stub
    worktree = tmp_path / "wt"
    worktree.mkdir()
    subprocess_run = __import__("subprocess").run
    subprocess_run(["git", "init", "-q", str(worktree)], check=True)
    subprocess_run(["git", "-C", str(worktree), "commit", "--allow-empty",
                    "-m", "seed", "-q"], check=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                        **__import__("os").environ})
    base = subprocess_run(["git", "-C", str(worktree), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()

    patches_dir = tmp_path / "patches"
    (patches_dir / "p_A").mkdir(parents=True)
    (patches_dir / "p_A" / "patch.diff").write_text("")  # empty = no-op
    (patches_dir / "p_B").mkdir(parents=True)
    (patches_dir / "p_B" / "patch.diff").write_text("")

    # stack with B before A, but B.parent_patch_id == A.patch_id
    stack = tmp_path / "stack.json"
    stack.write_text(json.dumps({
        "stack_id": "s_bad",
        "base_commit": base,
        "patches": ["p_A", "p_B"],
        "directions": ["scalar"],
        "composition_type": "same_direction",
        "apply_order": ["p_B", "p_A"],  # inverted!
        "selection_reason": ["x"],
        "risk": ["y"],
        "status": "pending_apply",
        "parent_links": {"p_B": "p_A", "p_A": "baseline"},  # new field
    }))

    apply_stack(stack_file=stack, worktree=worktree,
                patches_dir=patches_dir, dry_run=True)

    failure = stack.with_suffix(".apply_failure.json")
    assert failure.is_file()
    data = json.loads(failure.read_text())
    assert "parent" in data["reason"].lower()
```

- [ ] **Step 2: 给 `StackSpec` 加 `parent_links` 字段**

Read `src/perf_agent/models/stack.py`，在 `StackSpec` 中追加：

```python
parent_links: dict[str, str] = {}  # patch_id -> parent_patch_id (baseline 或 stack 内先序 patch_id)
```

并在 `tests/test_models_roundtrip.py::test_judgment_and_stack` 的 stack fixture 中加 `"parent_links": {"patch_001": "baseline", "patch_004": "patch_001"}`，断言解析成功。

- [ ] **Step 3: 跑测试确认失败**

Run: `pytest tests/test_patch_stack.py::test_apply_stack_rejects_inverted_parent_order -v`
Expected: FAIL（apply_stack 还没校验 parent_links）。

- [ ] **Step 4: 修改 `apply_stack`**

在 `src/perf_agent/tools/patch_stack.py` 的 `reset` 调用之后、`for patch_id in spec.apply_order` 循环之前，插入：

```python
# Parent-link order validation.
position = {pid: i for i, pid in enumerate(spec.apply_order)}
for child, parent in spec.parent_links.items():
    if parent == "baseline":
        continue
    if parent not in position:
        _write_failure(stack_file, child,
                       f"parent {parent!r} not in apply_order")
        if dry_run:
            _git(["reset", "--hard", spec.base_commit], cwd=worktree)
        return
    if position[parent] >= position[child]:
        _write_failure(stack_file, child,
                       f"parent {parent!r} must apply before {child!r} "
                       f"(positions {position[parent]} vs {position[child]})")
        if dry_run:
            _git(["reset", "--hard", spec.base_commit], cwd=worktree)
        return
```

- [ ] **Step 5: 跑测试确认通过**

Run: `pytest tests/test_patch_stack.py -v`
Expected: 全绿。

- [ ] **Step 6: 提交**

```bash
git add src/perf_agent/models/stack.py src/perf_agent/tools/patch_stack.py tests/test_patch_stack.py tests/test_models_roundtrip.py
git commit -m "feat(stack): parent_links + apply_order ordering check"
```

---

### Task 4.2: 改 `judge-evolve.md` stacking phase

**Files:**
- Modify: `.claude/agents/judge-evolve.md`

- [ ] **Step 1: 在 stacking phase 段的"Each stack"规则里增加约束**

在现有三条规则后追加：

````markdown
4. `parent_links` 字段必填：对 stack 内每个 patch，查其 `patch_registry[patch_id].parent_patch_id`：
   - 若 parent 是 `"baseline"` 或另一个本 stack 内的 patch，则在 stack spec 的 `parent_links` 里记一条
   - 否则 stack 不能成立（跨 stack 的父依赖不支持）—— skip
5. `apply_order` 必须满足：对每个 `parent_links[child] == parent_patch_id` 条目（parent != "baseline"），`apply_order.index(parent) < apply_order.index(child)`。
````

- [ ] **Step 2: 提交**

```bash
git add .claude/agents/judge-evolve.md
git commit -m "docs(agent): judge-evolve stacking enforces parent_links order"
```

---

## Self-review

### Spec 覆盖检查

| Spec 章节 | 对应任务 |
|---|---|
| §3 总体架构 | 所有 tasks |
| §4.1 search_tree.json | Task 3.1, 3.2 |
| §4.2 FamilyRecord.belief_by_parent | Task 1.1 |
| §4.3 parent_patch_id 三处 | Task 1.3 |
| §4.4 stagnation.json | Task 2.1, 2.2 |
| §4.5 Budgets.stagnation_K_* | Task 1.4 |
| §4.6 PatchSpec.parent_patch_id | Task 1.3 |
| §5 K 的语义（双计数器） | Task 2.2, 2.3 |
| §6 CLI 全量子命令 | Task 2.4, 3.4 |
| §7.1 plan.md Selection | Task 3.6 |
| §7.2 judge-evolve.md 改名+case ABC+tree-edit | Task 3.7 |
| §7.3 CLAUDE.md 联动 | Task 3.7 Step 5 |
| §9 M1-M4 milestone | 整个 plan 章节划分 |

所有章节均有对应 task，无缺口。

### 已知取舍

- `FamilyUpdate.parent_patch_id` 没在 spec §4 的字段变更里显式列出但在 §7.2 推理出来，Task 1.2 补齐——这是 spec 的隐含要求。
- `StackSpec.parent_links` 也是 spec §7.2 "stacking phase 改动" 推理出来的必要字段，Task 4.1 Step 2 引入，spec 可在后续小修中补进 §4。
- `rebuild_stagnation` 依赖 `artifacts/judgments/*.json` 文件布局，与现有 `patch_registry.artifacts.judgment` 字段一致；若未来 judgment 不落盘，此命令需要额外的 fallback——留作 FIXME。

### 不在 plan 范围内的项

已在 spec §2.2 明确划出，在此 plan 中亦不实现：rejected_marginal、apply_order 全排列、V 公式化、trace.jsonl、多 direction。

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-25-search-tree-and-stagnation.md`. Two execution options:

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints

Which approach?




