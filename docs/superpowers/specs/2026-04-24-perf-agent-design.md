# perf-agent 设计文档

- 日期:2026-04-24
- 状态:已通过 brainstorming,待用户审查
- 输入规范:`perf_agent_spec.md`
- 范围决策:Phase 1+2+3+4(框架与协议、git/patch/eval 工具、诊断/profiling 工具骨架、报告)。**不含** Phase 5 真实 Ascend 闭环;Ascend 相关动作以**配置化适配点**暴露
- 目标平台:**仅 Claude Code**(Codex 路线本期不交付)
- 组织方式:**方案 A 精简版**(`.claude/agents/<name>.md` 内嵌完整 system prompt;不生成 `prompts/`、`AGENTS.md`、`.claude/skills/`)

---

## §1 项目定位与范围

**交付物**:`/mnt/workspace/perf_agent/` 下一个文件驱动的 Claude Code 工作流项目。

**不做**:真实 Ascend 编译器调用、真实 profiler 数据采集;daemon / web 后端 / 数据库;对具体 kernel 仓库的硬编码绑定。

**成功标准**:
1. 在空仓库上能复现完整目录结构与所有模板文件
2. `pytest` 全绿(覆盖 schema round-trip、worktree 管理、patch apply、summarize、report)
3. 能用 fixture 数据走通一次完整 epoch:diagnose → plan → rewrite → eval → judge → stack → report,所有产物落盘且 schema 校验通过
4. `.claude/agents/` 下 5 个 subagent 可被 Claude Code 识别并调用

---

## §2 技术栈与依赖

**语言**:Python 3.10+(用 `match`、`X | Y` type union)。包管理用 `pyproject.toml`(PEP 621)。

**运行时依赖**

| 库 | 用途 |
|---|---|
| `pydantic>=2.6` | 所有 JSON 契约;自动生成 JSON Schema;运行时校验 |
| `jinja2` | `generate_report.py` 渲染 HTML |
| `pyyaml` | 读取用户填写的适配配置 |
| `typer` | 所有 `tools/*.py` 的 CLI 入口 |

**开发依赖**:`pytest>=8`、`pytest-cov`、`ruff`、`mypy`(strict 仅作用于 `src/perf_agent/`)。

**布局**:逻辑放在 `src/perf_agent/` 包内,`tools/<name>.py` 仅作薄壳,以保留与 spec §11 一致的 CLI 调用形式。

**不引入**:click、loguru、networkx、pandas、rich。

---

## §3 目录结构

```
perf-agent/
  README.md
  CLAUDE.md
  pyproject.toml
  .gitignore
  .ruff.toml

  .claude/
    agents/
      diagnose.md
      plan.md
      rewrite.md
      eval-profile.md
      judge-stack.md

  src/perf_agent/
    __init__.py
    models/
      __init__.py
      common.py
      task_packet.py
      diagnosis.py
      plan.py
      patch.py
      eval.py
      profile.py
      judgment.py
      stack.py
      state.py
    tools/
      worktree.py
      patch_stack.py
      evaluate.py
      profile.py
      analyze_perf.py
      analyze_scalar.py
      summarize.py
      report.py
    cli/
      __init__.py
      worktree.py
      patch_stack.py
      evaluate.py
      profile.py
      analyze_perf.py
      analyze_scalar.py
      summarize.py
      report.py
    directions/
      __init__.py
      loader.py

  tools/                              # 薄壳,与 spec §11 CLI 对齐
    manage_worktree.py
    apply_patch_stack.py
    evaluate_patch.py
    profile_kernel.py
    analyze_perf.py
    analyze_scalar.py
    summarize_results.py
    generate_report.py

  directions/
    README.md                         # 描述新增方向需要的 6 个文件
    scalar/
      direction.json
      actions.json
      diagnosis_schema.json           # 自动从 pydantic 导出
      rewrite_rules.md
      planner_prompt.md
      judge_rules.md

  state/                              # 初始模板,init_project.py 复制
    run_state.json
    baseline_state.json
    family_registry.json
    patch_registry.json
    stack_registry.json
    summary_latest.json

  task_packets/
    diagnose/example_diagnose_baseline_001.json
    plan/example_plan_epoch_001.json
    rewrite/example_rewrite_patch_001.json
    eval/example_eval_patch_001.json
    eval/example_profile_patch_001.json
    judge/example_judgment_patch_001.json
    stack/example_stack_001.json

  artifacts/
    diagnosis/.gitkeep
    profiling_summaries/.gitkeep
    patches/.gitkeep
    eval_results/.gitkeep
    judgments/.gitkeep
    stacks/.gitkeep
    reports/.gitkeep
    logs/.gitkeep

  worktrees/.gitkeep

  config/
    eval_config.example.yaml
    profile_config.example.yaml

  templates/
    report.html.j2

  fixtures/
    sample_repo/                      # 含 op_kernel/sfa_mla.h 占位
    sample_diagnosis.json
    sample_profile.json
    sample_eval_result.json
    mock_eval_config.yaml
    mock_profile_data.json

  tests/
    conftest.py
    test_models_roundtrip.py
    test_directions_loader.py
    test_worktree.py
    test_patch_stack.py
    test_evaluate.py
    test_summarize.py
    test_report.py
    test_analyze_scalar.py
    test_end_to_end_epoch.py

  scripts/
    init_project.py
    export_schemas.py
```

**与 spec §4 的偏离**:删除 `prompts/`、`AGENTS.md`、`.claude/skills/`(方案 A);新增 `src/perf_agent/`、`tests/`、`fixtures/`、`config/`、`templates/`、`scripts/`(§2 决定);`tools/*.py` 改为薄壳。

---

## §4 数据契约(Pydantic 模型)

集中在 `src/perf_agent/models/`。

### 4.1 共享枚举(`models/common.py`)

```python
class Direction(StrEnum):
    SCALAR, TRANSFER, PIPELINE, TILING, LAYOUT, FUSION, PARALLEL = ...

class PatchStatus(StrEnum):
    PROPOSED, VALIDATED_LOCAL, ACCEPTED_PARTIAL_STATIC,
    ACCEPTED_PARTIAL_PROFILED, PROMOTED_TO_STACK,
    ACCEPTED_FINAL, REJECTED = ...

class TaskType(StrEnum):
    DIAGNOSE, PLAN, REWRITE, EVAL_PROFILE, JUDGE, STACK = ...

class SourceLocation(BaseModel):
    file: str; line_start: int; line_end: int
```

`Direction` 是开放枚举,新增方向只需加成员。

### 4.2 Task Packets

继承 `TaskPacketBase`(`task_id`, `type`, `enabled_directions`),Discriminated Union 按 `type` 区分。

| 类 | 关键字段(取自 spec §9) |
|---|---|
| `DiagnoseTask` | `source_roots`, `entry_files`, `benchmark_case`, `output_file` |
| `PlanTask` | `inputs`, `budgets`, `output_plan` |
| `RewriteTask` | `patch_id`, `direction`, `family_id`, `action`, `target_region`, `target_metric`, `worktree`, `source_locations`, `constraints`, `outputs` |
| `EvalTask` | `patch_id`, `worktree`, `benchmark_case`, `guard_cases`, `run_compile/correctness/perf/static_reanalysis/profile`, 可选 `profile_mode`/`compare_to`, `outputs` |
| `JudgeTask` | `patch_id`, 输入产物路径列表 |
| `StackTask` | `stack_id`, `patches`, `worktree` |

### 4.3 Diagnosis

`DirectionDiagnosis` 含 `bottleneck_type`、`score`、`metrics`、`regions: list[Region]`。
`Diagnosis` 顶层含 `dominant_direction`、`direction_scores`(disabled 方向值为 `"not_enabled"`)、`directions: dict[Direction, DirectionDiagnosis]`(disabled 方向缺席,Validator 强制)。

### 4.4 Plan

`Family`(`family_id`, `direction`, `target_bottleneck`, `target_region`, `hypothesis`, `actions`, `expected_target_metric`, `risk`, `composability`)。
`PatchSpec`(`patch_id`, `family_id`, `direction`, `action`, `target_region`, `target_metric`, `source_locations`, `constraints`, `expected_effect`)。

**Validator**:`patch_specs[*].family_id ∈ families`、`patch_specs[*].direction == selected_direction`、`patch_specs[*].action ∈ family.actions`。

### 4.5 Patch / Rewrite

`PatchMeta`:`patch_id`、`direction`、`family_id`、`action`、`target_region`、`target_metric`、`files_touched`、`touch_fingerprint`、`dependencies`、`conflicts_with`、`composability`、`risk`。
`RewriteSummary`:`patch_id`、`status: "applied"|"failed_safely"`、`reason`、`files_touched`、`diff_lines_added/removed`。

### 4.6 Eval / Profile

字段 1:1 对齐 spec §9.4。关键点:
- `correctness.guard_cases: dict[str, "pass"|"fail"|"skipped"]`
- `target_metric.profile_delta_pct: float | "not_profiled"`
- `confidence.is_statistically_significant: bool`

### 4.7 Judgment / Stack

`Judgment`:`patch_id`、`status: PatchStatus`、`reasoning: dict[str, bool]`、`family_update`、`recommendations`。
`StackSpec`:`stack_id`、`base_commit`、`patches`、`directions`、`composition_type`、`apply_order`、`selection_reason`、`risk`、`status`。

**Validator**:`apply_order` 必须是 `patches` 的排列;`composition_type` 与 `directions` 长度一致。

### 4.8 State

`RunState`、`FamilyRegistry`、`PatchRegistry`、`StackRegistry`、`SummaryLatest` 按 spec §10 直译。Registry 顶层为 `dict[str, ...]`,用 `RootModel` 包装。

### 4.9 Schema 导出

`scripts/export_schemas.py` 把每个 `BaseModel` 的 JSON Schema 导出到 `directions/scalar/diagnosis_schema.json` 等位置;schema 文件不手写,永远与代码同步。

---

## §5 5 个 Subagent 定义(.claude/agents/)

每文件 = YAML frontmatter + Markdown system prompt。`tools` 字段限定 Claude Code 工具白名单,实现 spec §6 的职责隔离。

### 5.1 `diagnose.md`

- description:用于产出结构化性能瓶颈诊断
- tools:`Read, Glob, Grep, Bash`
- model:`sonnet`

要点:只读 `source_roots`/`entry_files`;必须调 `python tools/analyze_scalar.py` 取证据;输出符合 `Diagnosis` schema;disabled 方向必须 `"not_enabled"` 不可伪造;写 `<output_file>` 与 `<base>_summary.json`(≤2KB)。

### 5.2 `plan.md`

- description:选择方向并生成 families 与 patch_specs
- tools:`Read, Write`
- model:`opus`

要点:三阶段强制顺序(选方向 → 生成 family → 生成 patch_specs);必读 `family_registry.json` 的 `recent_failure_modes`;遵守 `task_packet.budgets`;为每个 patch_spec 同时写 `task_packets/rewrite/<patch_id>.json`。

### 5.3 `rewrite.md`

- description:对单个 patch spec 在 worktree 上做最小局部改写
- tools:`Read, Edit, Write, Bash`
- model:`sonnet`

要点:首步 `cd <worktree>` + `git status` 确认干净;只允许编辑 `source_locations` 列出文件;Edit 前必先 Read 对应行;改完 `git diff > patch.diff`;`git diff --numstat` 取行数填 `rewrite_summary.json`;不安全则写 `failed_safely` 退出,不生成空 diff。

### 5.4 `eval-profile.md`

- description:执行编译/正确性/性能/可选 profiling,产出结构化结果
- tools:`Read, Write, Bash`
- model:`sonnet`

要点:不直接调编译/profiler,而是调 `python tools/evaluate_patch.py --task <packet>`;profiling 必须先写汇总 JSON 再回报;不把原始 log 内容粘到主上下文;不做 accept/reject。

### 5.5 `judge-stack.md`

- description:基于 eval/profile 判定 patch 状态、维护 registries、必要时构造 stack
- tools:`Read, Write, Bash`
- model:`opus`

要点:决策树以 `directions/<direction>/judge_rules.md` 为准;写 `judgment.json` 后必须用 `tools/summarize_results.py --update-registries` 原子更新 registries;构造 stack 前必须 `apply_patch_stack.py --dry-run`;rejected 也保留 metadata,只改 status。

### 通用纪律(每 prompt 末尾追加同一段)

1. 看不到对话历史,只能依赖 task packet 与文件系统
2. 任何输出先写文件再回报路径,不粘大块 JSON 回主对话
3. 工作前用 `Read` 确认 task packet 完整;字段缺失时报错退出而不是猜
4. 失败时写 `<output>.failure.json`(含 `reason`/`partial_state`),让主 agent 可恢复

---

## §6 Main Agent 调度协议(CLAUDE.md)

`CLAUDE.md` 是项目根 Claude Code 上下文文件,自动加载到主 agent。

### 6.1 Goal

直接挪用 spec §1 的项目目标 + 当前 `enabled_directions: ["scalar"]`。

### 6.2 Hard Constraints(spec §7 直译)

1. 保算法语义
2. 保公共 host/kernel 接口
3. V1 不动 tiling/layout/buffer/parallel
4. 所有步骤产出结构化 artifacts 到磁盘
5. 不依赖长对话历史
6. 每步先读 `state/run_state.json` + `state/summary_latest.json`
7. 单 task packet 串行处理
8. 优先用工具而非推理

### 6.3 Main Agent 职责清单

**只做这 7 件事**:
1. `Read state/run_state.json` 与 `state/summary_latest.json`
2. 选下一个 task packet
3. 委派对应 subagent(Agent 工具,subagent_type=`.claude/agents` 中名)
4. 验证产出文件存在(`Read` / `Bash ls`)
5. 调 `python tools/summarize_results.py --update-registries` 更新 registries
6. 推进 `run_state.json` 的 `phase` 与 `epoch_id`
7. epoch 结束时调 `python tools/generate_report.py`

**禁止做**:直接 Read 源代码;直接 Edit 任何 patch;直接读原始 profiling log;自行做 patch accept/reject;把 subagent 大块 JSON 复制到自己上下文(只引用路径)。

### 6.4 Subagent 委派表

| 触发条件 | subagent | packet 来源 |
|---|---|---|
| baseline 阶段或新增分析需求 | diagnose | `task_packets/diagnose/<id>.json` |
| 有 fresh diagnosis 且未达 patch budget | plan | `task_packets/plan/<id>.json` |
| `task_packets/rewrite/` 有未消费 spec | rewrite | `task_packets/rewrite/<patch_id>.json` |
| 有 applied patch 或 stack 待测量 | eval-profile | `task_packets/eval/<id>.json` |
| 有未判定的 eval_result | judge-stack | `task_packets/judge/<id>.json`(主 agent 生成) |

主 agent 在每 subagent 完成后:决定下步类型 → Write 对应 task packet 文件(内容来自上一步产物的路径引用)→ 委派下一个 subagent。

### 6.5 Epoch 状态机(伪码,内嵌 CLAUDE.md)

```
phase: baseline_diagnosis
  → diagnose(baseline) → eval-profile(baseline, run_profile=true) → phase = planning

phase: planning
  → plan → 生成 N 个 rewrite packets → phase = rewriting

phase: rewriting
  loop over rewrite packets:
    rewrite → eval-profile(run_profile=false) → judge-stack
    if judgment recommends profile:
      eval-profile(run_profile=true) → judge-stack 再判一次
  patch budget 用尽 → phase = stacking

phase: stacking
  judge-stack 选 partial 组合 → 生成 stack_spec → apply_patch_stack
  → eval-profile(stack worktree) → judge-stack(stack 维度)
  → phase = reporting

phase: reporting
  summarize_results → generate_report → epoch_id += 1 → phase = planning
```

每次 phase 推进必须先 Write 更新 `run_state.json`,然后才委派下一 subagent。

### 6.6 Recovery 协议

中断后重启,主 agent 第一步必须:
1. 读 `state/run_state.json` 确定 `phase` 与 `epoch_id`
2. 读 `state/summary_latest.json` 了解上次结果
3. 扫 `task_packets/*/`:packet 存在但对应 output 不存在 → 未完成
4. 有未完成:重新委派对应 subagent
5. 否则按 `phase` 走正常状态机

不依赖任何对话历史。

### 6.7 工具速查

CLAUDE.md 列出 8 个 `tools/*.py` 命令的一行用法(取自 spec §11),让主 agent 不用猜参数。

### 6.8 Memory 提示

主 agent **不应**用 `auto memory` 记录运行中状态(`state/` 已是外部记忆)。Memory 仅用于跨项目/跨会话的用户偏好。

体量预估:CLAUDE.md ~200-280 行。

---

## §7 Direction 插件:scalar V1

### 7.1 文件清单

| 文件 | 内容 | 来源 |
|---|---|---|
| `direction.json` | enabled、target_metrics、allowed_actions、forbidden_changes | spec §8 直译 |
| `actions.json` | 每 action 的 applies_when/expected_effect/risks/composability | spec §8 + 补全 3 个 |
| `diagnosis_schema.json` | 由 `scripts/export_schemas.py` 自动导出 | 自动 |
| `rewrite_rules.md` | 改写硬规则,Rewrite Agent 执行前 Read | spec §8 |
| `planner_prompt.md` | Plan Agent 选中 scalar 时追加的方向指引 | 补充 |
| `judge_rules.md` | Judge Agent 对 scalar 方向的判定细则 | 补充 |

### 7.2 actions.json 补全的 3 个 action

`simplify_tail_check`、`simplify_sync_sequence`、`reduce_loop_ctrl` 在 spec `allowed_actions` 中出现但未给细则。补:

```json
{
  "simplify_tail_check": {
    "applies_when": ["tail_guard_count high", "guard 表达式可静态推导"],
    "expected_effect": {"tail_guard_count": "decrease", "branch_count": "decrease"},
    "risks": ["边界元素漏处理"],
    "composability": "medium"
  },
  "simplify_sync_sequence": {
    "applies_when": ["sync_ctrl_count high", "相邻 sync 之间无依赖切换"],
    "expected_effect": {"sync_ctrl_count": "decrease"},
    "risks": ["跨阶段事件丢失", "可能改变 pipeline 序"],
    "composability": "low"
  },
  "reduce_loop_ctrl": {
    "applies_when": ["loop_ctrl_count high", "循环界已知"],
    "expected_effect": {"loop_ctrl_count": "decrease", "scalar_cycles": "decrease"},
    "risks": ["展开导致指令缓存压力", "尾部循环遗漏"],
    "composability": "high"
  }
}
```

### 7.3 planner_prompt.md 要点

- `direction_scores[scalar] >= 0.6` 才考虑选 scalar(否则 selection_reason 必须显式说明)
- family 命名:`scalar_<bottleneck-keyword>_v<n>`
- 同 region 内多 action 可进同一 family;跨 region 拆多 family
- V1 不许引入 `forbidden_changes` 任一动作

### 7.4 judge_rules.md 要点

| 条件 | 判定 |
|---|---|
| compile pass + correctness pass + `target_metric.static_delta_pct <= -3` + `performance.delta_pct >= -1` | `accepted_partial_static`,recommend `run_profile` |
| 同上 + 已 profiled + `profile.target_metric_diff.delta_pct <= -5` + `is_statistically_significant` | `accepted_partial_profiled` |
| `performance.delta_pct >= 5` + 上述前置满足 | `accepted_final` |
| compile fail / correctness fail | `rejected`,family `recent_failure_modes` 追加 |
| target_metric 未改善但 perf 未回归 | `validated_local`(保留低优先级) |
| `verdict.bottleneck_shift` 含 transfer/pipeline 提示 | recommendations 追加 `"diagnose_after_patch:transfer"` |

### 7.5 插件加载机制(`src/perf_agent/directions/loader.py`)

```python
class DirectionPlugin(BaseModel):
    direction: Direction
    enabled_in_v1: bool
    target_metrics: list[str]
    allowed_actions: list[str]
    forbidden_changes: list[str]
    actions: dict[str, ActionSpec]
    rewrite_rules_path: Path
    planner_prompt_path: Path
    judge_rules_path: Path

def load_direction(name: str, root: Path = Path("directions")) -> DirectionPlugin: ...
def load_enabled_directions(state: RunState) -> dict[Direction, DirectionPlugin]: ...
```

校验:`actions.json` 的 keys ⊆ `direction.json.allowed_actions`。

### 7.6 未来方向占位

`directions/README.md` 描述新增方向需要的 6 个文件清单;**不**预生成 transfer/pipeline 等空目录(YAGNI)。

---

## §8 工具脚本设计

### 8.1 worktree.py

```
manage_worktree create --repo PATH --commit SHA --worktree DIR
manage_worktree list   --repo PATH
manage_worktree remove --worktree DIR [--force]
manage_worktree status --worktree DIR
```

底层 `git worktree`。`create` 写 `<worktree>/.perf_agent_meta.json`(base_commit、创建时间、关联 patch_id)。

### 8.2 patch_stack.py

```
apply_patch_stack --stack PATH --worktree DIR [--dry-run]
```

读 `StackSpec` → reset 到 `base_commit` → 按 `apply_order` 依次 `git apply --check`(dry)或 `git apply` + `git commit`。任一冲突写 `<stack>.apply_failure.json` 含失败 patch_id 与冲突文件,**不**继续后续 patch。成功后写 `StackSpec.status = "applied"`。

### 8.3 evaluate.py(核心适配点)

```
evaluate_patch --task task_packets/eval/<id>.json
```

读 `EvalTask` 与 `config/eval_config.yaml`:

```yaml
compile_cmd: "make -C {worktree} BENCHMARK={benchmark_case}"
correctness_cmd: "pytest {worktree}/tests/correctness -k {benchmark_case}"
perf_cmd: "{worktree}/bench --case {benchmark_case} --repeat {repeat} --json"
perf_output_parser: "json"
perf_output_regex: "p50_us=([0-9.]+)"
noise_threshold_pct: 2.0
```

模板替换变量集白名单化(`worktree`/`benchmark_case`/`repeat`)。每步 stdout/stderr → `artifacts/logs/<patch_id>_<step>.log`。perf 重复 `repeat` 次(默认 7),计算 `noise_level_pct = std/mean*100`。与 `compare_to`(baseline eval_result)对比算 `delta_pct`。

`run_static_reanalysis=true` 时调 `analyze_scalar.py` 在 patch 后源码上重跑,取 `target_metric.static_delta_pct`。

**Mock 路径**:`mock_eval_config.yaml` 用 `echo ok` + 固定 JSON 输出,测试与 demo 走通。

**边界**:不自动 retry;不做随机种子控制(由 perf_cmd 自负)。

### 8.4 profile.py

```
profile_kernel --task task_packets/eval/profile_<id>.json
```

读 `config/profile_config.yaml`:

```yaml
profile_cmd: "ascend-profiler --kernel {kernel_name} --case {benchmark_case} --output {raw_output}"
parser: "ascend"
parser_module: ""
```

`parser=mock` 直接读 fixture JSON。`parser=ascend` 留 stub:返回带 `parser_status: "not_implemented"` 的 `ProfileSummary`,主 agent 识别并跳过。

输出严格按 `ProfileSummary`。`raw_log_path` 副字段;Judge prompt 明确禁止读它。

### 8.5 analyze_perf.py

V1 内部:
- 调 `analyze_scalar` 拿 scalar 指标
- 其他方向输出 `"not_enabled"`
- `score_scalar(metrics) -> float`(简单加权:addr_calc 0.4 + branch 0.2 + ...)
- 组装 `Diagnosis` 写 `output_file` + `<base>_summary.json`

未来加方向:加 `score_<direction>` + 对应 analyzer。

### 8.6 analyze_scalar.py(轻量启发式)

正则识别函数体与循环;循环体内统计:
- `addr_calc_count`:含 `+/-/*` 且操作数包含循环索引
- `branch_count`:`if (` 出现次数
- `loop_ctrl_count`:嵌套深度 × 出现次数
- `tail_guard_count`:`if (.*[<>=].*tail|remain|last)`
- `sync_ctrl_count`:`SyncAll|Barrier|WaitFlag|SetFlag` 关键字
- 同函数连续循环聚合为 `Region`

输出 `DirectionDiagnosis` 片段(由 `analyze_perf` 拼装)。

**已知局限**:正则方案对宏展开/模板代码不准。文件头注释明确局限并指引未来切 tree-sitter 的接口点(`Tokenizer` protocol)。

### 8.7 summarize.py

```
summarize_results --state-dir state --artifacts-dir artifacts
summarize_results --update-registries --judgment artifacts/judgments/<id>.json
```

- 全量:扫 artifacts → 刷新 `summary_latest.json`(dominant_direction、best_family、active_partial_patches、recent_failures、next_recommendations)
- 增量:把单 judgment 应用到 `patch_registry.json` / `family_registry.json`,**原子写**(tmp + `os.replace`)

### 8.8 report.py

```
generate_report --state-dir state --artifacts-dir artifacts --output PATH
```

读 state + 最近 N 个 epoch 的 judgments/profiles → `templates/report.html.j2` 渲染。包含:当前 epoch/phase/enabled_directions、Family 树、性能趋势、Partial pool / Stack 列表、最近 failure modes。

纯静态 HTML + 内联 CSS,无 JS,不依赖 CDN。

### 8.9 tools/<name>.py 薄壳

```python
# tools/manage_worktree.py
from perf_agent.cli.worktree import app
if __name__ == "__main__":
    app()
```

8 个文件每个 3 行;subagent prompt 中命令路径与 spec §11 完全一致。

---

## §9 测试 + 错误处理 + 实现路线

### 9.1 测试策略

| 层 | 文件 | 内容 | 用例数 |
|---|---|---|---|
| 单元-模型 | `test_models_roundtrip.py` | 每模型用 spec §9/§10 JSON 做 round-trip;Validator 反例 | ~30 |
| 单元-direction | `test_directions_loader.py` | 加载 scalar plugin、actions ⊆ allowed、缺文件报错可读 | ~6 |
| 集成-工具 | `test_worktree.py` | tmp git repo + create/list/status/remove + meta 文件 | ~8 |
| 集成-工具 | `test_patch_stack.py` | 顺序应用成功;构造冲突验证 dry-run 不污染 worktree | ~5 |
| 集成-工具 | `test_evaluate.py` | mock_eval_config 走完 compile/correctness/perf;noise 计算;perf 失败时降级 | ~6 |
| 集成-工具 | `test_analyze_scalar.py` | sample_repo/sfa_mla.h 验证 schema + 关键 region 被识别 | ~4 |
| 集成-工具 | `test_summarize.py` | judgments → registry 增量更新原子性 | ~4 |
| 集成-工具 | `test_report.py` | 全字段 fixture → HTML 渲染断言 | ~3 |
| 端到端 | `test_end_to_end_epoch.py` | **核心验收**:不调 LLM,test 内手写每 subagent 产出,按状态机推进,验证 phase 推进 / registry 状态 / 最终 report.html | 1 大用例 |

**不做**:不真调 LLM;不测 `.claude/agents/` 能否被 Claude Code 加载(harness 行为不属可控范围)。

**覆盖率门**:`pytest --cov=perf_agent --cov-fail-under=80`,排除 `cli/`。

### 9.2 错误处理总原则

| 场景 | 行为 |
|---|---|
| Schema 校验失败 | `pydantic.ValidationError`;subagent prompt 含"自修复"约定 |
| 子进程非 0 | **不 raise**;落 `<output>.failure.json` 含 `step/returncode/stderr_tail`;退出码 0 |
| 入参缺失/类型错 | typer 自动处理,退出码 2 |
| 文件不存在(state/packet) | `FileNotFoundError` 直接抛(程序性错误) |
| 适配点未实现 | 返回 `parser_status: "not_implemented"`,主 agent 跳过 |
| 原子写中断 | `os.replace(tmp, target)` POSIX 原子;无需 lock |
| 长 log 文件 | 只写盘不读回内存;subagent 强制只读 summary JSON |

**关键不变量**:任何 subagent 退出后,文件系统永远处"主 agent 可恢复"状态——要么 task 完成(output 存在且 schema 合法),要么失败(`.failure.json` 存在),无第三态。

### 9.3 实现路线(11 commits)

| # | Commit | 内容 | 测试 |
|---|---|---|---|
| 1 | `chore: scaffold project` | pyproject、README、.gitignore、.ruff.toml、空包、conftest | `pytest` 收集 0 用例退 0 |
| 2 | `feat(models): pydantic contracts` | 全部模型 + validators + `export_schemas.py` | `test_models_roundtrip.py` |
| 3 | `feat(directions): scalar plugin` | `directions/scalar/*` + loader | `test_directions_loader.py` |
| 4 | `feat(tools): worktree management` | tools/worktree + cli + 薄壳 + meta | `test_worktree.py` |
| 5 | `feat(tools): patch stack apply` | tools/patch_stack + cli + 薄壳 | `test_patch_stack.py` |
| 6 | `feat(tools): evaluate with adapter` | evaluate + 配置 + mock fixture + 薄壳 | `test_evaluate.py` |
| 7 | `feat(tools): analyze_scalar + analyze_perf` | 启发式扫描 + 多方向打分骨架 + sample_repo | `test_analyze_scalar.py` |
| 8 | `feat(tools): profile_kernel adapter` | profile 适配点 + mock parser + 配置 | `test_evaluate.py` 加 profile 子用例 |
| 9 | `feat(tools): summarize + report` | summarize + report + Jinja 模板 | `test_summarize.py` + `test_report.py` |
| 10 | `feat(agents): subagents + protocol` | `.claude/agents/` 5 个 + CLAUDE.md + task packet 示例 + state 模板 + `init_project.py` | 手动核对 |
| 11 | `test: end-to-end fixture epoch` | E2E + 完整 fixtures | E2E 用例绿,coverage ≥ 80% |

### 9.4 交付完成定义(DoD)

1. `pip install -e .[dev]` 成功
2. `pytest` 全绿,coverage ≥ 80%
3. `ruff check .` 与 `mypy src/perf_agent` 无错
4. `python scripts/init_project.py` 在空目录铺出可用结构
5. `python tools/generate_report.py …` 在 fixture 数据下成功生成 HTML
6. Claude Code `claude` 启动时 `/agents` 列出 5 个 subagent
7. README 含:安装、跑通 fixture epoch、对接真实 Ascend 的 4 步指南、限制与未来方向

---

## 附录 A:与 spec 的偏离汇总

| spec 位置 | 原内容 | 偏离 | 原因 |
|---|---|---|---|
| §4 目录 `prompts/` | 5 个详细 prompt 文件 | 删除,内嵌入 `.claude/agents/` | 方案 A 精简,避免双处同步 |
| §4 目录 `AGENTS.md` | Codex 协议 | 删除 | 本期仅 Claude Code |
| §4 目录 `.claude/skills/` | 5 个 SKILL.md | 删除 | 与 `.claude/agents/` 语义重复 |
| §4 目录 `tools/*.py` | 直接业务逻辑 | 改为薄壳,逻辑入 `src/perf_agent/` | 可 import 与测试 |
| §4 目录 | 未提 `tests/`/`fixtures/`/`config/`/`templates/`/`scripts/` | 新增 | 测试与适配配置必需 |
| §8 actions.json | 仅 3 个 action 有细则 | 补全另 3 个(simplify_tail_check 等) | 与 allowed_actions 对齐 |
| §11 工具接口 | 未规定参数解析框架 | 选 typer | 与 pyproject 生态一致 |
| §12 epoch | 未规定 recovery 机制 | 加 §6.6 recovery 协议 | 主 agent 中断重启必需 |

## 附录 B:未来扩展接入点

- 新增 direction:加 `directions/<name>/` 6 个文件 + `score_<name>` 函数 + analyzer
- 接入真实 Ascend profiler:`config/profile_config.yaml` 写实际命令 + 实现 `parser_module`
- 接入 Codex:基于 `.claude/agents/` 反向生成 `AGENTS.md` + `skills/<name>/SKILL.md`
- 升级 analyze_scalar 到 tree-sitter:替换 `Tokenizer` protocol 实现
- 多 epoch 趋势:report 已预留位置,数据来自历次 `summary_latest.json`(归档为 `summary_epoch_<n>.json`)


