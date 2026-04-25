下面这版是 **可直接交给 Codex / Claude Code 落地的实现方案**。
我按你的最终目标重新整理为：**全方向性能优化 Agent 架构，V1 只启用 scalar 方向**。

这里特别注意两点：

1. **Claude Code 可以用真实 custom subagents**，官方文档明确支持自定义 subagent，用 description 决定委派、限制工具、隔离上下文。([Claude API Docs][1])
2. **Codex 更适合用 AGENTS.md + skills + task packet 来模拟 subagent 工作流**；Codex 官方说明会读取 `AGENTS.md` 作为项目指令，skills 也采用 `SKILL.md` 目录并按需加载，适合做上下文控制。([OpenAI 开发者][2])

---

# 1. 项目定位

项目名建议：

```text
perf-agent/
```

不要叫 `scalar-agent`，因为 scalar 只是 V1 的第一个 direction。

一句话目标：

```text
构建一个运行在 Claude Code / Codex CLI 中的长时性能优化 agent，
通过 direction 插件、短上下文子 agent、状态文件、profiling 证据、
partial patch 保留和 patch stack 机制，对已有 Ascend 算子进行可恢复的性能优化。
```

V1 只启用：

```json
{
  "enabled_directions": ["scalar"]
}
```

未来扩展：

```json
{
  "enabled_directions": [
    "scalar",
    "transfer",
    "pipeline",
    "tiling",
    "layout",
    "fusion",
    "parallel"
  ]
}
```

---

# 2. 总体模块图

```text
                         ┌──────────────────────────────┐
                         │          Main Agent           │
                         │ Claude Code / Codex CLI       │
                         ├──────────────────────────────┤
                         │ 1. 读取 state                 │
                         │ 2. 选择 next task             │
                         │ 3. 调用 subagent / skill      │
                         │ 4. 更新 registry              │
                         │ 5. 控制 epoch                 │
                         └──────────────┬───────────────┘
                                        │
        ┌───────────────────────────────┼───────────────────────────────┐
        │                               │                               │
        ▼                               ▼                               ▼
┌──────────────────┐          ┌──────────────────┐           ┌──────────────────┐
│ Diagnose Agent   │          │ Plan Agent       │           │ Rewrite Agent    │
│ 多方向瓶颈诊断    │          │ 方向选择+策略规划 │           │ 局部代码改写      │
└────────┬─────────┘          └────────┬─────────┘           └────────┬─────────┘
         │                             │                              │
         ▼                             ▼                              ▼
 perf_diagnosis.json          patch_family/spec.json             patch.diff
         │                             │                              │
         └──────────────────┬──────────┴──────────────┬──────────────┘
                            │                         │
                            ▼                         ▼
                   ┌──────────────────┐      ┌──────────────────┐
                   │ Eval+Profile     │      │ Judge+Stack      │
                   │ 编译/精度/性能/profile │ │ 判定+patch栈组合 │
                   └────────┬─────────┘      └────────┬─────────┘
                            │                         │
                            ▼                         ▼
                 eval_result/profile_summary    registry/summary
```

---

# 3. 子 agent 设计原则

这里的 “subagent” 分两种实现方式：

## Claude Code 实现方式

Claude Code 里可以直接创建 custom subagents：

```text
.claude/agents/diagnose.md
.claude/agents/plan.md
.claude/agents/rewrite.md
.claude/agents/eval-profile.md
.claude/agents/judge-stack.md
```

Claude Code 官方文档说明 custom subagents 可以用 focused system prompt、工具限制、模型选择来专门处理特定任务，并且有助于把探索和实现从主上下文中隔离出去。([Claude API Docs][1])

## Codex 实现方式

Codex 侧用：

```text
AGENTS.md
skills/
  diagnose/SKILL.md
  plan/SKILL.md
  rewrite/SKILL.md
  eval-profile/SKILL.md
  judge-stack/SKILL.md
```

Codex 官方文档说明 Codex 会在工作前读取 `AGENTS.md`，而 skills 是包含 `SKILL.md` 的目录，并按需加载完整指令，这正适合做长任务的上下文控制。([OpenAI 开发者][2])

---

# 4. 目录结构

让 Codex / Claude Code 先按这个目录生成工程：

```text
perf-agent/
  README.md
  AGENTS.md                 # Codex 用
  CLAUDE.md                 # Claude Code 用，可简短
  .claude/
    agents/
      diagnose.md
      plan.md
      rewrite.md
      eval-profile.md
      judge-stack.md
    skills/
      diagnose/SKILL.md
      plan/SKILL.md
      rewrite/SKILL.md
      eval-profile/SKILL.md
      judge-stack/SKILL.md

  prompts/
    main.md
    diagnose.md
    plan.md
    rewrite.md
    eval_profile.md
    judge_stack.md

  directions/
    scalar/
      direction.json
      actions.json
      diagnosis_schema.json
      rewrite_rules.md
      planner_prompt.md
      judge_rules.md

    transfer/
      direction.json
      actions.json
      diagnosis_schema.json
      rewrite_rules.md
      planner_prompt.md
      judge_rules.md

    pipeline/
    tiling/
    layout/
    fusion/
    parallel/

  state/
    run_state.json
    baseline_state.json
    family_registry.json
    patch_registry.json
    stack_registry.json
    summary_latest.json

  task_packets/
    diagnose/
    plan/
    rewrite/
    eval/
    judge/
    stack/

  artifacts/
    diagnosis/
    profiling_summaries/
    patches/
    eval_results/
    judgments/
    stacks/
    reports/
    logs/

  worktrees/
    baseline/
    patch_*/
    stack_*/

  tools/
    analyze_perf.py
    analyze_scalar.py
    profile_kernel.py
    evaluate_patch.py
    manage_worktree.py
    apply_patch_stack.py
    summarize_results.py
    generate_report.py
```

---

# 5. 五个核心 subagent

V1 保留 5 个，避免一上来太复杂：

```text
1. Diagnose Agent
2. Plan Agent
3. Rewrite Agent
4. Eval+Profile Agent
5. Judge+Stack Agent
```

后续 V2 再拆：

```text
Eval+Profile -> Eval Agent + Profile Agent
Judge+Stack  -> Judge Agent + Stack Agent
```

---

# 6. Main Agent 职责

Main Agent 只做调度，不做重活。

## Main Agent 只允许做

```text
1. 读取 state/run_state.json
2. 读取 state/summary_latest.json
3. 选择下一个 task packet
4. 调用对应 subagent / skill
5. 检查输出文件是否生成
6. 更新 registry
7. 推进 epoch
```

## Main Agent 不应该做

```text
1. 不直接分析源码
2. 不直接改代码
3. 不直接解读原始 profiling 日志
4. 不直接做 patch 接受判断
5. 不把长历史塞给下一个 agent
```

---

# 7. AGENTS.md 草案

可以直接放到根目录：

```md
# Perf Agent Operating Protocol

You are running inside Codex CLI or Claude Code.

## Goal

Build and operate a long-running performance optimization workflow for existing Ascend kernels.

V1 enabled direction:
- scalar

Future directions:
- transfer
- pipeline
- tiling
- layout
- fusion
- parallel

## Hard Constraints

1. Preserve algorithm semantics.
2. Preserve public host/kernel interfaces unless explicitly allowed.
3. In V1, do not change major tiling, layout, buffer, or parallel mapping strategy.
4. Every step must write structured artifacts to disk.
5. Do not rely on long chat history.
6. Always read `state/run_state.json` and `state/summary_latest.json` before choosing the next task.
7. Process one task packet at a time.
8. Prefer tools over manual reasoning for analysis, evaluation, profiling, and worktree operations.

## Subagent Modes

The main agent must switch into one of these modes:

1. Diagnose Agent
2. Plan Agent
3. Rewrite Agent
4. Eval+Profile Agent
5. Judge+Stack Agent

Each mode must:
- Read only its task packet and required input files.
- Produce structured output.
- Avoid doing work outside its responsibility.

## Patch Rules

A patch is not rejected only because end-to-end latency improvement is small.

Small patches may be retained as partial patches if:
- compile passes
- correctness passes
- target metric improves
- end-to-end performance does not clearly regress
- side effects are acceptable
- patch is local and composable

## Patch Stack Rules

Partial patches may be combined into patch stacks.

Stacks must be represented by JSON files and applied through git worktree plus patch diffs.

Never rely on memory to remember patch composition.

## Profiling Rules

Profiling is evidence, not raw context.

Do not pass raw profiling logs to planning or judging. Always summarize them into JSON.

Baseline must be profiled.
Promising patches may be profiled.
Rejected patches usually do not require profiling.

## Epoch Rules

Each epoch should:
1. choose one or two directions/families
2. generate a small number of patch specs
3. rewrite patches
4. evaluate patches
5. retain partial patches
6. build at most a few patch stacks
7. update `summary_latest.json`

Keep the state compact.
```

---

# 8. Direction 插件：V1 scalar

## `directions/scalar/direction.json`

```json
{
  "direction": "scalar",
  "enabled_in_v1": true,
  "target_metrics": [
    "scalar_cycles",
    "addr_calc_count",
    "branch_count",
    "loop_ctrl_count",
    "sync_ctrl_count",
    "tail_guard_count"
  ],
  "allowed_actions": [
    "hoist_loop_invariant",
    "cache_common_offset",
    "merge_guard",
    "simplify_tail_check",
    "simplify_sync_sequence",
    "reduce_loop_ctrl"
  ],
  "forbidden_changes": [
    "major_tiling_change",
    "major_layout_change",
    "parallel_mapping_change",
    "algorithm_semantics_change"
  ]
}
```

## `directions/scalar/actions.json`

```json
{
  "hoist_loop_invariant": {
    "applies_when": [
      "addr_calc_count high",
      "expression loop invariant",
      "region inside hot loop"
    ],
    "expected_effect": {
      "addr_calc_count": "decrease",
      "scalar_cycles": "decrease"
    },
    "risks": [
      "offset semantics changed",
      "tail path mismatch"
    ],
    "composability": "high"
  },
  "cache_common_offset": {
    "applies_when": [
      "same offset expression repeated",
      "source region has repeated addr calc"
    ],
    "expected_effect": {
      "addr_calc_count": "decrease"
    },
    "risks": [
      "cache variable lifetime too wide",
      "wrong branch-specific offset"
    ],
    "composability": "high"
  },
  "merge_guard": {
    "applies_when": [
      "branch_count high",
      "tail_guard_count high"
    ],
    "expected_effect": {
      "branch_count": "decrease",
      "tail_guard_count": "decrease"
    },
    "risks": [
      "boundary condition changed"
    ],
    "composability": "medium"
  }
}
```

## `directions/scalar/rewrite_rules.md`

```md
# Scalar Rewrite Rules

Allowed actions:
- hoist_loop_invariant
- cache_common_offset
- merge_guard
- simplify_tail_check
- simplify_sync_sequence
- reduce_loop_ctrl

General rules:
1. Preserve algorithm semantics.
2. Do not change tiling, layout, or parallel mapping.
3. Only change local scalar/control/address-computation code.
4. Prefer introducing local const variables over broad refactors.
5. Avoid increasing live ranges too much.
6. If tail behavior differs across branches, do not merge guards unless clearly equivalent.
7. If event ordering is involved, preserve ordering unless the patch spec explicitly targets sync simplification.
```

---

# 9. 各 Subagent 输入输出

## 9.1 Diagnose Agent

### 职责

输出多方向性能诊断。V1 只启用 scalar。

### 输入

```text
task_packets/diagnose/*.json
directions/scalar/*
目标源码路径
tools/analyze_perf.py
tools/analyze_scalar.py
```

### 输出

```text
artifacts/diagnosis/<diagnosis_id>.json
artifacts/diagnosis/<diagnosis_id>_summary.json
```

### Task Packet

```json
{
  "task_id": "diagnose_baseline_001",
  "type": "diagnose",
  "enabled_directions": ["scalar"],
  "source_roots": ["op_host/", "op_kernel/"],
  "entry_files": ["sfa_mla.cpp", "sfa_mla.h"],
  "benchmark_case": "long_seq_decode_case1",
  "output_file": "artifacts/diagnosis/baseline_perf_diagnosis.json"
}
```

### 输出 Schema

```json
{
  "diagnosis_id": "baseline_perf_diagnosis",
  "enabled_directions": ["scalar"],
  "dominant_direction": "scalar",
  "direction_scores": {
    "scalar": 0.82,
    "transfer": "not_enabled",
    "pipeline": "not_enabled",
    "tiling": "not_enabled",
    "layout": "not_enabled"
  },
  "directions": {
    "scalar": {
      "bottleneck_type": "scalar_overhead",
      "score": 0.82,
      "metrics": {
        "total_est_cycles": 3100,
        "addr_calc_count": 380,
        "branch_count": 42,
        "loop_ctrl_count": 96,
        "sync_ctrl_count": 18,
        "tail_guard_count": 27
      },
      "regions": [
        {
          "name": "calc_offset",
          "score": 0.86,
          "metrics": {
            "est_cycles": 1100,
            "addr_calc_count": 180
          },
          "source_locations": [
            {
              "file": "op_kernel/sfa_mla.h",
              "line_start": 920,
              "line_end": 980
            }
          ],
          "candidate_actions": [
            "hoist_loop_invariant",
            "cache_common_offset"
          ]
        }
      ]
    }
  }
}
```

### Prompt 文件

`prompts/diagnose.md`

```md
# Diagnose Agent

You are Diagnose Agent.

Goal:
- Produce a structured performance diagnosis.
- V1 only enables scalar direction.
- Do not plan patches.
- Do not rewrite code.
- Do not make final acceptance decisions.

Rules:
1. Only analyze enabled directions.
2. Prefer analyzer tool output over speculation.
3. If information is uncertain, use "unknown".
4. Produce direction-aware diagnosis.
5. Include source locations for actionable regions.
6. Mark disabled directions as not_enabled.

Output:
- perf diagnosis JSON
- compact summary JSON
```

---

## 9.2 Plan Agent

### 职责

先选择 direction，再生成 family 和 patch spec。V1 只选 scalar。

### 输入

```text
state/summary_latest.json
artifacts/diagnosis/*.json
artifacts/profiling_summaries/*.json
state/family_registry.json
directions/<direction>/planner_prompt.md
directions/<direction>/actions.json
```

### 输出

```text
artifacts/plans/plan_epoch_x.json
task_packets/rewrite/patch_xxx.json
```

### Task Packet

```json
{
  "task_id": "plan_epoch_001",
  "type": "plan",
  "enabled_directions": ["scalar"],
  "inputs": {
    "diagnosis": "artifacts/diagnosis/baseline_perf_diagnosis.json",
    "profile_summary": "artifacts/profiling_summaries/baseline_profile.json",
    "family_registry": "state/family_registry.json",
    "summary": "state/summary_latest.json"
  },
  "budgets": {
    "max_families": 2,
    "max_patch_specs_per_family": 2
  },
  "output_plan": "artifacts/plans/plan_epoch_001.json"
}
```

### Plan 输出

```json
{
  "plan_id": "plan_epoch_001",
  "selected_direction": "scalar",
  "selection_reason": "scalar has highest direction score and profiling confirms scalar cycles are significant",
  "families": [
    {
      "family_id": "scalar_reduce_addr_calc_v1",
      "direction": "scalar",
      "target_bottleneck": "addr_calc_overhead",
      "target_region": "calc_offset",
      "hypothesis": "Repeated address arithmetic in calc_offset contributes to scalar overhead.",
      "actions": ["hoist_loop_invariant", "cache_common_offset"],
      "expected_target_metric": "scalar_cycles",
      "risk": "medium",
      "composability": "high"
    }
  ],
  "patch_specs": [
    {
      "patch_id": "patch_001",
      "family_id": "scalar_reduce_addr_calc_v1",
      "direction": "scalar",
      "action": "hoist_loop_invariant",
      "target_region": "calc_offset",
      "target_metric": "scalar_cycles",
      "source_locations": [
        {
          "file": "op_kernel/sfa_mla.h",
          "line_start": 920,
          "line_end": 980
        }
      ],
      "constraints": [
        "preserve_algorithm_semantics",
        "do_not_change_tiling",
        "do_not_change_layout",
        "do_not_change_parallel_mapping"
      ],
      "expected_effect": {
        "target_metric_delta_pct": -5
      }
    }
  ]
}
```

### Prompt 文件

`prompts/plan.md`

```md
# Plan Agent

You are Plan Agent.

Goal:
- Select an enabled optimization direction.
- Generate patch families and patch specs.
- V1 only enables scalar, but use generic direction-aware schema.

Rules:
1. First choose direction based on diagnosis and profile summary.
2. Then generate patch families within that direction.
3. Do not exhaust a family because one previous patch failed.
4. Prefer small, safe, composable patches.
5. Each patch spec must include direction, family, target region, action, target metric, constraints, expected effect.
6. Respect budgets from task packet.
7. In V1, do not propose tiling/layout/parallel changes.

Output:
- plan JSON
- rewrite task packets for each patch spec
```

---

## 9.3 Rewrite Agent

### 职责

根据 patch spec 做最小局部代码改写，生成 diff。

### 输入

```text
task_packets/rewrite/*.json
目标 worktree
directions/<direction>/rewrite_rules.md
prompts/rewrite.md
```

### 输出

```text
artifacts/patches/patch_xxx/patch.diff
artifacts/patches/patch_xxx/patch_meta.json
artifacts/patches/patch_xxx/rewrite_summary.json
```

### Task Packet

```json
{
  "task_id": "rewrite_patch_001",
  "type": "rewrite",
  "patch_id": "patch_001",
  "direction": "scalar",
  "family_id": "scalar_reduce_addr_calc_v1",
  "action": "hoist_loop_invariant",
  "target_region": "calc_offset",
  "target_metric": "scalar_cycles",
  "worktree": "worktrees/patch_001",
  "source_locations": [
    {
      "file": "op_kernel/sfa_mla.h",
      "line_start": 920,
      "line_end": 980
    }
  ],
  "constraints": [
    "preserve_algorithm_semantics",
    "do_not_change_tiling",
    "do_not_change_layout",
    "do_not_change_parallel_mapping"
  ],
  "outputs": {
    "patch_diff": "artifacts/patches/patch_001/patch.diff",
    "patch_meta": "artifacts/patches/patch_001/patch_meta.json",
    "rewrite_summary": "artifacts/patches/patch_001/rewrite_summary.json"
  }
}
```

### patch_meta.json

```json
{
  "patch_id": "patch_001",
  "direction": "scalar",
  "family_id": "scalar_reduce_addr_calc_v1",
  "action": "hoist_loop_invariant",
  "target_region": "calc_offset",
  "target_metric": "scalar_cycles",
  "files_touched": ["op_kernel/sfa_mla.h"],
  "touch_fingerprint": [
    "op_kernel/sfa_mla.h:920-980:calc_offset"
  ],
  "dependencies": [],
  "conflicts_with": [],
  "composability": "high",
  "risk": "medium"
}
```

### Prompt 文件

`prompts/rewrite.md`

```md
# Rewrite Agent

You are Rewrite Agent.

Goal:
- Apply exactly one patch spec to a local worktree.
- Produce a minimal, reviewable, reversible diff.

Rules:
1. Only edit files and regions specified in the rewrite task.
2. Only perform the specified action.
3. Load direction-specific rewrite rules.
4. Do not change major tiling, layout, buffer, or parallel mapping unless explicitly allowed.
5. Do not change algorithm semantics.
6. Do not refactor unrelated code.
7. Prefer small local changes.
8. If the patch cannot be safely applied, write a failure summary instead of forcing a risky rewrite.
9. Always produce patch_meta and rewrite_summary.

Output:
- patch.diff
- patch_meta.json
- rewrite_summary.json
```

---

## 9.4 Eval+Profile Agent

### 职责

统一执行编译、正确性、性能测试、可选 profiling。

### 输入

```text
task_packets/eval/*.json
patch worktree / stack worktree
tools/evaluate_patch.py
tools/profile_kernel.py
baseline profile summary
```

### 输出

```text
artifacts/eval_results/*.json
artifacts/profiling_summaries/*.json
artifacts/logs/*.log
```

### Task Packet

```json
{
  "task_id": "eval_patch_001",
  "type": "eval_profile",
  "patch_id": "patch_001",
  "direction": "scalar",
  "worktree": "worktrees/patch_001",
  "benchmark_case": "long_seq_decode_case1",
  "guard_cases": [
    "small_seq_case",
    "tail_shape_case"
  ],
  "run_compile": true,
  "run_correctness": true,
  "run_perf": true,
  "run_static_reanalysis": true,
  "run_profile": false,
  "outputs": {
    "eval_result": "artifacts/eval_results/patch_001_eval.json"
  }
}
```

### Profile 模式

```json
{
  "run_profile": true,
  "profile_mode": "direction_focus",
  "profile_direction": "scalar",
  "compare_to": "artifacts/profiling_summaries/baseline_profile.json"
}
```

### eval_result.json

```json
{
  "patch_id": "patch_001",
  "direction": "scalar",
  "compile": "pass",
  "correctness": {
    "primary_case": "pass",
    "guard_cases": {
      "small_seq_case": "pass",
      "tail_shape_case": "pass"
    }
  },
  "performance": {
    "baseline_us": 138.2,
    "candidate_us": 136.9,
    "delta_pct": 0.94,
    "repeat": 7,
    "warmup": 3,
    "metric": "p50_latency",
    "noise_level_pct": 1.1
  },
  "target_metric": {
    "name": "scalar_cycles",
    "static_delta_pct": -8.5,
    "profile_delta_pct": "not_profiled"
  },
  "side_effects": {
    "transfer": "unknown",
    "pipeline": "unknown",
    "register_pressure": "unknown"
  },
  "logs": {
    "compile_log": "artifacts/logs/patch_001_compile.log",
    "correctness_log": "artifacts/logs/patch_001_correctness.log",
    "perf_log": "artifacts/logs/patch_001_perf.log"
  }
}
```

### profile_summary.json

```json
{
  "profile_id": "patch_001_profile",
  "patch_id": "patch_001",
  "direction": "scalar",
  "path_cost_model": {
    "scalar_cycles": 15800,
    "mte2_cycles": "unknown",
    "mte1_cycles": "unknown",
    "mte3_cycles": "unknown",
    "vector_cycles": "unknown",
    "cube_cycles": "unknown",
    "sync_cycles": 900
  },
  "target_metric_diff": {
    "metric": "scalar_cycles",
    "baseline": 18200,
    "candidate": 15800,
    "delta_pct": -13.2
  },
  "confidence": {
    "level": "medium",
    "sample_count": 5,
    "noise_level_pct": 1.4,
    "is_statistically_significant": true
  },
  "verdict": {
    "target_metric_improved": true,
    "target_hotspot_hit": true,
    "bottleneck_shift": "scalar_to_transfer_possible"
  }
}
```

### Prompt 文件

`prompts/eval_profile.md`

```md
# Eval+Profile Agent

You are Eval+Profile Agent.

Goal:
- Execute validation and measurement tasks.
- Produce structured eval and profile summaries.
- Do not judge patch acceptance.

Rules:
1. Run compile if requested.
2. Run correctness if requested.
3. Run primary benchmark and guard cases if requested.
4. Run profiling only if run_profile=true.
5. Summarize profiling into JSON. Do not expose raw logs as main output.
6. Always record log paths.
7. Include noise level and sample count when possible.
8. Do not decide accepted/rejected status.

Output:
- eval_result.json
- optional profile_summary.json
```

---

## 9.5 Judge+Stack Agent

### 职责

判定 patch 状态，维护 registry，并在 partial 足够时构造 patch stack。

### 输入

```text
artifacts/eval_results/*.json
artifacts/profiling_summaries/*.json
artifacts/patches/*/patch_meta.json
state/family_registry.json
state/patch_registry.json
state/stack_registry.json
```

### 输出

```text
artifacts/judgments/*.json
更新 state/patch_registry.json
更新 state/family_registry.json
更新 state/stack_registry.json
可选生成 task_packets/eval/eval_stack_xxx.json
```

### 判断状态

```text
proposed
validated_local
accepted_partial_static
accepted_partial_profiled
promoted_to_stack
accepted_final
rejected
```

### Judgment 示例

```json
{
  "patch_id": "patch_001",
  "status": "accepted_partial_static",
  "reasoning": {
    "compile_pass": true,
    "correctness_pass": true,
    "target_metric_improved": true,
    "profiled": false,
    "perf_non_regressive": true,
    "composable": true
  },
  "family_update": {
    "family_id": "scalar_reduce_addr_calc_v1",
    "belief_score_delta": 0.05,
    "next_policy": "profile_this_patch_before_stack"
  },
  "recommendations": [
    "run_profile",
    "keep_in_partial_pool"
  ]
}
```

### Stack Spec 示例

```json
{
  "stack_id": "stack_001",
  "base_commit": "abc123",
  "patches": ["patch_001", "patch_004"],
  "directions": ["scalar"],
  "composition_type": "same_direction",
  "apply_order": ["patch_001", "patch_004"],
  "selection_reason": [
    "both are accepted_partial_profiled or high-score static partial",
    "different target regions",
    "no conflicts_with relation",
    "high composability"
  ],
  "risk": [
    "combined changes may alter offset lifetime"
  ],
  "status": "pending_apply"
}
```

### Prompt 文件

`prompts/judge_stack.md`

```md
# Judge+Stack Agent

You are Judge+Stack Agent.

Goal:
- Judge patch value using target metric, performance, correctness, profile evidence, and side effects.
- Preserve useful partial patches.
- Build patch stacks when partial patches can compose.

Rules:
1. Do not reject a patch only because end-to-end speedup is small.
2. If target metric improves, correctness passes, and perf is non-regressive, keep as partial.
3. Distinguish accepted_partial_static and accepted_partial_profiled.
4. Do not exhaust a family because one implementation failed.
5. Update family belief_score based on evidence.
6. Build stacks only from compatible patches.
7. Prefer patches with different regions or complementary actions.
8. Do not combine patches with explicit conflicts.
9. Always write judgment JSON and update registries.

Output:
- judgment JSON
- updated registries
- optional stack task packet
```

---

# 10. State 文件

## `state/run_state.json`

```json
{
  "task_id": "perf_opt_sfa_mla_001",
  "phase": "baseline_diagnosis",
  "epoch_id": 0,
  "baseline_commit": "abc123",
  "enabled_directions": ["scalar"],
  "current_direction": "scalar",
  "next_tasks": [
    "task_packets/diagnose/diagnose_baseline_001.json"
  ],
  "budgets": {
    "max_patches_per_epoch": 4,
    "max_profile_runs_per_epoch": 2,
    "max_stack_trials_per_epoch": 2,
    "max_failed_rewrites_per_family": 3
  }
}
```

## `state/family_registry.json`

```json
{
  "scalar_reduce_addr_calc_v1": {
    "family_id": "scalar_reduce_addr_calc_v1",
    "direction": "scalar",
    "target_bottleneck": "addr_calc_overhead",
    "target_region": "calc_offset",
    "status": "promising",
    "belief_score": 0.65,
    "attempts": 0,
    "accepted_partial_static": 0,
    "accepted_partial_profiled": 0,
    "accepted_final": 0,
    "recent_failure_modes": [],
    "next_policy": "continue"
  }
}
```

## `state/patch_registry.json`

```json
{
  "patch_001": {
    "patch_id": "patch_001",
    "direction": "scalar",
    "family_id": "scalar_reduce_addr_calc_v1",
    "status": "proposed",
    "base_commit": "abc123",
    "target_region": "calc_offset",
    "action": "hoist_loop_invariant",
    "target_metric": "scalar_cycles",
    "touch_fingerprint": [],
    "dependencies": [],
    "conflicts_with": [],
    "composability": "unknown",
    "metrics": {},
    "side_effects": {},
    "artifacts": {}
  }
}
```

## `state/summary_latest.json`

```json
{
  "epoch_id": 0,
  "enabled_directions": ["scalar"],
  "dominant_direction": "unknown",
  "dominant_hotspot": "unknown",
  "best_family": "unknown",
  "active_partial_patches": [],
  "recent_failures": [],
  "next_recommendations": [
    "run baseline diagnosis"
  ]
}
```

---

# 11. 工具脚本接口

## `tools/manage_worktree.py`

```bash
python tools/manage_worktree.py create \
  --repo /path/to/repo \
  --commit abc123 \
  --worktree worktrees/patch_001
```

## `tools/apply_patch_stack.py`

```bash
python tools/apply_patch_stack.py \
  --stack artifacts/stacks/stack_001.json \
  --worktree worktrees/stack_001
```

## `tools/analyze_perf.py`

```bash
python tools/analyze_perf.py \
  --task task_packets/diagnose/diagnose_baseline_001.json
```

## `tools/analyze_scalar.py`

```bash
python tools/analyze_scalar.py \
  --source-root /path/to/repo \
  --entry-file op_kernel/sfa_mla.h \
  --output artifacts/diagnosis/scalar_raw.json
```

## `tools/evaluate_patch.py`

```bash
python tools/evaluate_patch.py \
  --task task_packets/eval/eval_patch_001.json
```

## `tools/profile_kernel.py`

```bash
python tools/profile_kernel.py \
  --task task_packets/eval/profile_patch_001.json
```

## `tools/summarize_results.py`

```bash
python tools/summarize_results.py \
  --state-dir state \
  --artifacts-dir artifacts
```

## `tools/generate_report.py`

```bash
python tools/generate_report.py \
  --state-dir state \
  --artifacts-dir artifacts \
  --output artifacts/reports/report.html
```

---

# 12. Epoch 执行流程

```text
Epoch 0:
  1. Diagnose baseline
  2. Eval+Profile baseline
  3. Plan first scalar families

Normal Epoch:
  1. Plan 1~2 families
  2. Generate 1~4 patch specs
  3. Rewrite patches
  4. Fast eval patches
  5. Profile promising patches
  6. Judge patches
  7. Build 0~2 stacks
  8. Eval/profile stacks
  9. Judge stacks
  10. summarize_results.py updates summary_latest.json
```

---

# 13. Codex / Claude Code 第一批落地任务

你可以直接把下面这段贴给 Codex / Claude Code：

```text
Implement a Claude Code / Codex CLI workflow project named perf-agent.

This is not a daemon or backend service. It is a file-driven, task-packet-driven LLM agent workflow.

Goal:
Build a long-running recoverable performance optimization workflow for existing Ascend kernels.

Architecture:
- Main Agent controls tasks through state files.
- Five subagent modes:
  1. Diagnose
  2. Plan
  3. Rewrite
  4. Eval+Profile
  5. Judge+Stack
- Direction plugin system:
  V1 enables only scalar direction.
  The framework must allow future directions: transfer, pipeline, tiling, layout, fusion, parallel.

Core requirements:
1. Use JSON state files as external memory.
2. Use task packets for each subagent task.
3. Use git worktree for patch and stack isolation.
4. Store each patch as patch.diff plus patch_meta.json.
5. Support partial patch retention:
   - accepted_partial_static
   - accepted_partial_profiled
6. Support patch stack promotion.
7. Profiling output must be summarized into structured JSON.
8. Do not rely on long conversation context.
9. Generate HTML reports.

First implementation target:
Run one scalar optimization loop:
baseline diagnosis -> baseline profile -> plan scalar patch -> rewrite -> eval -> optional profile -> judge -> optional stack -> report.
```

---

# 14. 建议开发顺序

## Phase 1：框架与协议

```text
README.md
AGENTS.md
CLAUDE.md
prompts/*.md
directions/scalar/*.json
directions/scalar/*.md
state/*.json 初始模板
task_packets 示例
```

## Phase 2：Git / patch / eval 工具

```text
tools/manage_worktree.py
tools/apply_patch_stack.py
tools/evaluate_patch.py
```

## Phase 3：诊断与 profiling 工具

```text
tools/analyze_perf.py
tools/analyze_scalar.py
tools/profile_kernel.py
```

## Phase 4：报告与摘要

```text
tools/summarize_results.py
tools/generate_report.py
```

## Phase 5：跑通 V1 scalar 闭环

```text
baseline diagnose
baseline profile
plan scalar patch
rewrite patch
eval patch
judge partial/final
build stack
report
```

---

# 15. 最终版本一句话

最终落地版本就是：

```text
perf-agent:
一个 direction-aware 的 Claude Code / Codex CLI 性能优化工作流。
V1 只启用 scalar，但所有 schema、registry、task packet、judge 和 patch stack
都按全方向性能优化设计。
```

这样你可以快速从 scalar 跑通闭环，同时不会把系统做死。后面加 MTE、pipeline、tiling、layout，只需要补 direction 插件和对应工具，不需要推翻主架构。

[1]: https://docs.anthropic.com/en/docs/claude-code/sub-agents?utm_source=chatgpt.com "Create custom subagents - Claude Code Do
