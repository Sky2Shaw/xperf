# Search Tree + Stagnation: parent-aware 搜索状态与多 epoch 抗遗漏

**Status**: Draft
**Date**: 2026-04-25
**Scope**: perf-agent v1（仅 `scalar` direction）
**Inspiration**: K-Search (Cao et al., arXiv:2602.19128v1, Feb 2026)

---

## 1. 问题陈述

当前 perf-agent 在多 epoch 优化循环里存在两类典型遗漏：

1. **写不出来 = 永久放弃**：rewrite 一次 `failed_safely` 直接产生 reject Judgment，family 进入 `exhausted`，plan 之后再也不会选同一个方向。`p_scalar_precompute_intrin_dealbmm2_v1_a` 失败后必须靠人工补 `v1_b` 的 task packet。

2. **单步无收益 = 永久放弃**：eval 通过但 J 未越过 best 时，judge 倾向出 reject 或 partial，**该 (family, parent) 不会被进一步精修**。这与 K-Search 论文指出的 non-monotonic 优化路径相违（论文 §3.4 的 split_k 案例：在 root 层无效，但作为强 fusion kernel 之上的 composable optimization 极有效）。

此外，`family_registry.belief_score` 是单一 scalar，丢失了"该 family 仅在某个父 patch 之上才 work"这一上下文。

## 2. 目标与非目标

### 2.1 目标

- G1. 把 reject 从一次性事件改为滑动窗口判定（stagnation K）
- G2. 把 family belief 升级为 `(family, parent)` 二元上下文
- G3. 把搜索过程显式建模为可观测的树（root → open / closed 节点 + V 优先级）
- G4. stack 组装时强制满足 parent → child 的应用顺序

### 2.2 非目标（划出范围）

- N1. rejected patch 复活作 bridge node（留 P1）
- N2. stack apply_order 全排列搜索（留 P1）
- N3. V 从历史观测自动推导（本版仍由 LLM 给）
- N4. 跨 epoch trace.jsonl in-context experience（留 P1）
- N5. direction 多于 scalar 的开放（与本 spec 正交，仍由 `enabled_directions` 守门）

## 3. 总体架构

```
state/
├── search_tree.json          ← 新增：树形 SearchState（节点 V、kind、children）
├── stagnation.json           ← 新增：(family, parent) 双计数器
├── family_registry.json      ← 改：belief_score → belief_by_parent
├── patch_registry.json       ← 改：增加 parent_patch_id
└── run_state.json            ← 改：budgets 增加 stagnation_K_rewrite/perf

src/perf_agent/
├── models/
│   ├── search_tree.py        ← 新增 (SearchTree, TreeNode)
│   └── stagnation.py         ← 新增 (StagnationStore, StagnationEntry)
└── tools/
    └── search_tree.py        ← 新增 CLI：select/insert/update/prune/close + stagnation 子命令

.claude/agents/
├── plan.md                   ← 改：从 frontier select；frontier 空时主动 Insert
└── judge-evolve.md           ← 由 judge-stack.md 改名 + 改写
```

### 3.1 数据流（每 epoch 一轮）

```
plan
  ├─ Bash: search_tree.py select --top N
  └─ for each open node: 写 task_packets/rewrite/<patch_id>.json (含 parent_patch_id)

rewrite (在 worktrees/<parent_patch_id> 基础上叠加 patch)
   ↓
eval-profile
   ↓
judge-evolve
  ├─ 写 Judgment + summarize_results.py --update-registries
  ├─ stagnation 操作：
  │   case A (rewrite failed_safely):  inc-stagnation --kind rewrite_fail
  │   case B (eval J ≤ best):          inc-stagnation --kind perf_no_best
  │   case C (eval J > best):          reset-stagnation + close 节点
  └─ tree-edit ops（仅 case C 后或 LLM 主动）：Insert / Update V / Prune
```

## 4. Schema 详细变更

### 4.1 `state/search_tree.json`（新增）

```python
class TreeNode(BaseModel):
    node_id: str                        # "<family_id>::<parent_patch_id>"
    family_id: str
    parent_patch_id: str                # baseline 用固定值 "baseline"
    kind: Literal["open", "closed"]
    intent: str                         # 自然语言 δ
    V: float = Field(ge=0.0, le=1.0)    # LLM 给
    children: list[str] = []            # 子 node_id
    closed_patches: list[str] = []      # kind=closed 时挂实体化 patch_id
    created_round: int
    last_updated_round: int

class SearchTree(BaseModel):
    root: str = "root"                  # parent_patch_id = "baseline"
    nodes: dict[str, TreeNode]
```

### 4.2 `FamilyRecord` 改字段

```diff
 class FamilyRecord(BaseModel):
     family_id: str
     direction: Direction
     target_bottleneck: str
     target_region: str
     status: Literal["promising", "exhausted", "failed", "accepted"]
-    belief_score: float
+    belief_by_parent: dict[str, float]   # parent_patch_id → score, clamp [-1, 1]
     attempts: int
     accepted_partial_static: int
     accepted_partial_profiled: int
     accepted_final: int
     recent_failure_modes: list[str]
     next_policy: str
```

### 4.3 `PatchRecord` / `PatchMeta` / `PatchSpec` 加字段

```diff
 class PatchRecord(BaseModel):
     patch_id: str
+    parent_patch_id: str                # "baseline" 或某个已 accepted patch_id
     direction: Direction
     family_id: str
     ...
```

`PatchMeta` 与 `PatchSpec` 同步增加 `parent_patch_id`，由 plan 写入、rewrite 透传。

### 4.4 `state/stagnation.json`（新增）

```python
class StagnationEntry(BaseModel):
    rewrite_fail_streak: int = 0
    perf_no_best_streak: int = 0
    best_J_so_far: float = 0.0
    last_round: int = 0

class StagnationStore(RootModel[dict[str, StagnationEntry]]):
    pass   # key = "<family_id>::<parent_patch_id>"
```

### 4.5 `Budgets` 加 K

```diff
 class Budgets(BaseModel):
     max_patches_per_epoch: int
     max_profile_runs_per_epoch: int
     max_stack_trials_per_epoch: int
     max_failed_rewrites_per_family: int
+    stagnation_K_rewrite: int = 3
+    stagnation_K_perf: int = 5
```

## 5. K 的语义

K 是**对单个 (family, parent) 节点的容错预算**，不影响其他节点也不影响整体 budget。

| streak | +1 触发 | reset 触发 | streak ≥ K 时 |
|---|---|---|---|
| `rewrite_fail_streak` | rewrite 返回 `failed_safely` | 任意一次 rewrite 成功产出可评估 patch | judge-evolve 调 `prune` |
| `perf_no_best_streak` | rewrite 成功且 eval 通过，但 J ≤ best_J_so_far | 出现新的 best | judge-evolve 调 `prune` |

**K_w 与 K_p 分开**的理由：rewrite 失败便宜（不进 eval），容忍少；perf 不过 best 贵，但偶有 non-monotonic 路径，应允许多试几次。默认 K_w=3, K_p=5，可在 `Budgets` 调整。

## 6. `tools/search_tree.py` CLI

唯一改写 `state/search_tree.json` + `state/stagnation.json` 的入口。Agent 不直接 Edit JSON。

### 6.1 子命令

```bash
# Selection (plan)
python tools/search_tree.py select --top N [--direction scalar]
  → stdout: JSON list of TreeNode (kind=open，已过滤 streak≥K 的节点)，按 V desc

# Insert (judge-evolve)
python tools/search_tree.py insert \
  --parent-node <node_id> --family <family_id> \
  --intent "<δ>" --V 0.7 --round <n>

# Update V
python tools/search_tree.py update --node <node_id> --V 0.4 --round <n>

# Prune
python tools/search_tree.py prune --node <node_id> --reason "<short>"

# Close (open → closed，挂实体化 patch)
python tools/search_tree.py close \
  --node <node_id> --patch-id <patch_id> --J <float>

# Stagnation 操作
python tools/search_tree.py inc-stagnation \
  --kind {rewrite_fail|perf_no_best} \
  --family <family_id> --parent <parent_patch_id> \
  [--J <float>] --round <n>
  → stdout: {"streak": N, "should_prune": bool, "K": K_used}

python tools/search_tree.py reset-stagnation \
  --family <family_id> --parent <parent_patch_id> \
  --J <float> --round <n>

# Recovery
python tools/search_tree.py rebuild-stagnation
  → 扫 patch_registry + judgments，重生成 stagnation.json
```

### 6.2 输出契约

每个子命令一行 JSON 到 stdout：
```json
{"ok": true, "node_id": "...", "kind": "closed", "next_round": 48}
```
失败：
```json
{"ok": false, "error": "node_not_found", "node_id": "..."}
```
退出码 0/1 与 `ok` 同步。

### 6.3 原子性

每个子命令 = read-modify-write tmp+rename，单文件操作。`close` 与 `reset-stagnation` 可能配对调用，失败一个不污染另一个（stagnation 可由 `rebuild-stagnation` 恢复）。

### 6.4 与 `summarize_results.py` 关系

- `summarize_results --update-registries` 仍负责 `patch_registry` / `family_registry.belief_by_parent` 写入
- belief 与 V **解耦**：belief 是统计观测，V 是 LLM 主观信念。判断 V 是否更新由 judge-evolve 显式决定，不自动同步

## 7. Agent prompt 改动

### 7.1 `.claude/agents/plan.md`

**Selection 步骤替换**：

1. `Bash: python tools/search_tree.py select --top <budgets.max_patches_per_epoch>`
2. 对每个返回的 open 节点，生成 1 个 PatchSpec：
   - `family_id` = 节点的 family_id
   - `parent_patch_id` = 节点的 parent_patch_id
   - 具体 action / target_region 等仍由 LLM 基于 diagnosis + intent 文本生成
3. 当 `select` 返回不足 N 时，plan **先**触发"扩展 root frontier"——直接写若干 `insert` 命令把新的高层 intent 加入 root，再重 select

**Hard rule 增加**：

- 不得省略 PatchSpec 的 `parent_patch_id`
- 不得直接修改 `search_tree.json` 文件，所有 Insert 通过 CLI

### 7.2 `.claude/agents/judge-evolve.md`（由 `judge-stack.md` 改名）

**Required judging steps 增补**：

```
6. 根据 eval_result + rewrite_summary 选择 stagnation 操作：
   case A (rewrite_summary.status == "failed_safely"):
     Bash: python tools/search_tree.py inc-stagnation \
       --kind rewrite_fail --family <f> --parent <p> --round <r>
     若 stdout.should_prune: Bash: search_tree.py prune --node <id> --reason "rewrite_fail_streak >= K_w"

   case B (eval 通过且 J ≤ best_J_so_far):
     Bash: search_tree.py inc-stagnation --kind perf_no_best \
       --family <f> --parent <p> --J <J> --round <r>
     若 should_prune: prune

   case C (eval 通过且 J > best_J_so_far):
     Bash: search_tree.py reset-stagnation --family <f> --parent <p> --J <J> --round <r>
     Bash: search_tree.py close --node <id> --patch-id <patch_id> --J <J>

7. Tree-edit ops（仅 case C 后或 LLM 主动判断）：
   - Insert: 对 closed 节点提问"在 patch_id <X> 之上还应尝试哪些 intent？"，逐个调 insert
   - Update: 对 frontier 上其它 open 节点重新评估 V，逐个调 update
   - Prune: 主动剪除死路（独立于 stagnation 触发）
```

**Stacking phase 改动**：

- 候选池仍是 `patch_registry` 里 `status ∈ {accepted_partial_*, accepted_final}`
- 增加约束：组装 stack 时，若 patch B 的 `parent_patch_id == A.patch_id`，apply_order 必须 A 在 B 前
- 其它（touch_fingerprint / conflicts_with）保持

**Hard rule 增加**：

- 不得手写 `search_tree.json` / `stagnation.json`
- 即使认为某 family "无救"，不得直接改 `family_registry.status='exhausted'`，只能 prune 该 family 的所有 open 节点

### 7.3 联动改动

- `CLAUDE.md` Subagent Dispatch Table 与状态机里 `judge-stack` → `judge-evolve`
- `task_packets/judge/` 路径不变（task type 仍是 `judge`）

## 8. 落地后的改进（验收角度）

1. **不再丢失"v1_a 写挂 → v1_b 没机会"类 patch**（rewrite_fail_streak 滑动窗口）
2. **不再丢失"单次 0 提升但累积有价值"类 patch**（perf_no_best_streak）
3. **同一 family 在不同 parent 上的价值独立追踪**（belief_by_parent + tree 上下文）
4. **stack 组装满足 parent 链顺序**（dry-run 校验）
5. **可观测性提升**：`search_tree.json` 一份即可还原论文 Figure 2 类的搜索拓扑
6. **可恢复性提升**：`rebuild-stagnation` 命令可从 patch_registry + judgment 历史完全重建

## 9. 分阶段实现 milestone

### M1 — 字段扩展 + 硬切换 schema

- 改 models：PatchRecord / PatchMeta / FamilyRecord / Budgets / PatchSpec 加字段
- 写 `scripts/migrate_state_v2.py`：一次性重置 state/*.json
  - `belief_score: x` → `belief_by_parent: {"baseline": x}`
  - PatchRecord 缺失 `parent_patch_id` 默认填 `"baseline"`
- **验收**：现有 epoch 端到端 fixture 全绿；state/*.json 通过新 model 校验

### M2 — stagnation.json + stagnation 子命令

- 新增 model `StagnationStore`、文件 `state/stagnation.json`
- 实现 CLI 子命令：`inc-stagnation` / `reset-stagnation` / `rebuild-stagnation`
- 改 `judge-stack.md`（暂不改名）调用上述命令；**暂不**做 prune（tree 还没建）
- **验收**：单测覆盖 streak +1 / reset / rebuild；e2e 跑一轮 stagnation.json 字段正确

### M3 — search_tree.json + 树形 selection（核心）

- 新增 model `SearchTree/TreeNode`、文件 `state/search_tree.json`
- CLI 增 `select` / `insert` / `update` / `prune` / `close`
- 一次性脚本：从现有 family_registry 初始化 root frontier
- 改 `plan.md`：Selection 改调 `select --top N`；frontier 不足时先 Insert
- **改名**：`judge-stack.md` → `judge-evolve.md`，CLAUDE.md 同步
- 改 `judge-evolve.md`：增加 case A/B/C 的 prune 触发、case C 的 close、tree-edit ops
- **验收**：fixture epoch 跑通后 search_tree.json 拓扑合理；stagnation prune 真能剪枝；删 search_tree 可冷启动

### M4 — stack 组装 parent-aware 约束

- 改 `judge-evolve.md` stacking phase：候选池 + apply_order parent 链约束
- 改 `apply_patch_stack.py` dry-run 校验顺序合法性
- **验收**：stack fixture 含 parent 链场景，校验通过

## 10. 风险与缓解

| 风险 | 缓解 |
|---|---|
| LLM 给的 V 漂移（同一节点反复 update 趋于 0.5） | judge-evolve 的 prompt 显式要求 update 时给出"基于哪条新证据"，且 belief_by_parent 仍由 statistics 维护，可作为人工对照 |
| frontier 永远满（plan 永远不主动 Insert） | plan 的 select 必须在返回少于 N 时强制 Insert；stagnation prune 也会持续清理过期节点 |
| stagnation streak 与 belief 不一致 | 两者并存：streak 是局部硬决策，belief 是历史统计；judge prompt 要求 update belief 与 streak 解释 |
| 改名导致历史 task packet 类型错配 | 仅改 agent 文件名，task type / 文件路径不变，历史 packet 仍兼容 |
| migration 脚本误伤 | 一次性脚本只重置（不丢字段），并写 `state.backup_<timestamp>/` 备份 |

## 11. 与 K-Search 论文的对应关系

| 论文概念 | 本 spec 对应 |
|---|---|
| Search State `S_t` (tree) | `state/search_tree.json` |
| Action `a = (x_parent, δ)` | TreeNode `(parent_patch_id, intent)` |
| Priority Score `V` | `TreeNode.V`，LLM 维护 |
| Local Refinement + Stagnation K | `stagnation.json` 双 streak + K_w/K_p |
| World Model Update (Insert/Update/Prune) | judge-evolve 在 case C 后调用 CLI |
| Closed / Open 节点 | `TreeNode.kind` |
| Co-evolving via in-context learning | 留 P1（trace.jsonl） |
| MAP-Elites baseline 的失败 | 即本 spec 要避免的两类遗漏 |
