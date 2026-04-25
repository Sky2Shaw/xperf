# Epoch Loop Stop Conditions: 让 main agent 跨 epoch 持续运行至条件触发

**Status**: Draft
**Date**: 2026-04-25
**Scope**: perf-agent v1 main agent 控制循环
**Related**: 与 `2026-04-25-search-tree-and-stagnation-design.md` 中的 family-level stagnation 互不重叠 —— 本 spec 处理 **epoch-level** 终止判定。

---

## 1. 问题陈述

当前 main agent 完成一个 epoch 的 `reporting` 阶段(写完 `epoch_<n>.html`)后,会以"本轮交付完成"为由把控制权交还给用户。`CLAUDE.md` 状态机里 `reporting → epoch_id += 1; phase = planning` 的循环只在文档上成立,实际运行从未跨 epoch 自动延续。

期望:main agent **跨 epoch 持续推进**,直到满足明确的停止条件才退出。

## 2. 目标 / 非目标

### 2.1 目标
- G1. 在 `state/run_state.json` 中显式声明停止条件,可配置。
- G2. 提供单一判定入口 `tools/check_stop_conditions.py`,main agent 不自行算逻辑。
- G3. 在 epoch 边界跟踪 stagnation(基于 `all_time_best_stack`),自动维护计数。
- G4. 提供"逃生舱":用户手改 state 字段即可在下一个 epoch 边界优雅停止。
- G5. 跨 epoch 进度对用户可见 —— 边界处打印一行简短状态。

### 2.2 非目标
- N1. 不替代 family-level stagnation(那是 search tree 内部的精修判定,见 sibling spec)。
- N2. 不引入 wall-clock 时长上限(YAGNI;若需要后续可加)。
- N3. 不做"自动调参"(stop 阈值始终由用户配置,工具不修改)。
- N4. 不引入会话外的 wrapper / scheduler。

## 3. 总体设计

### 3.1 `state/run_state.json` 新增字段

```json
"stop_conditions": {
  "max_epochs": 10,
  "stagnation_epochs": 2,
  "improvement_min_delta_pct": 0.5,
  "improvement_min_snr": 1.5,
  "manual_stop": false
},
"stagnation_tracking": {
  "best_delta_pct": -1.83,
  "best_stack_id": "stack_scalar_xepoch_3way_001",
  "last_improvement_epoch": 5,
  "epochs_since_improvement": 0
}
```

字段语义:
- `max_epochs`:`epoch_id` 达到该值即停(含等号)。
- `stagnation_epochs`:`epochs_since_improvement` 达到该值即停。
- `improvement_min_delta_pct`:本轮 best 必须比上轮 best 至少多降这么多绝对百分点才算改进(默认 0.5)。
- `improvement_min_snr`:同时要求新 best 的 SNR ≥ 该值,避免在噪声里刷计数(默认 1.5)。
- `manual_stop`:用户随时手改为 `true` → 下一次检查必停。

### 3.2 新增 `tools/update_stagnation.py`

输入:无参数,直接读 `state/run_state.json`。

行为:
1. 读取当前 `all_time_best_stack` 与 `stagnation_tracking`。
2. 若 `(best.delta_pct < tracking.best_delta_pct - improvement_min_delta_pct) AND (best.snr >= improvement_min_snr)`:
   - 更新 `best_delta_pct` / `best_stack_id` / `last_improvement_epoch = epoch_id`
   - `epochs_since_improvement = 0`
3. 否则:`epochs_since_improvement += 1`
4. 原子写回(tmp + rename)。

输出:stdout 一行 JSON 摘要。

### 3.3 新增 `tools/check_stop_conditions.py`

读 `state/run_state.json`,输出:

```json
{
  "should_stop": true,
  "reason": "stagnation_epochs reached (2/2)",
  "next_phase": "planning",
  "next_epoch_id": 6
}
```

判定优先级(从高到低):
1. `manual_stop == true` → reason `"manual_stop=true in run_state"`
2. `epoch_id >= max_epochs` → reason `"max_epochs reached (N/N)"`
3. `epochs_since_improvement >= stagnation_epochs` → reason `"stagnation_epochs reached (K/K)"`
4. 否则 `should_stop=false`

退出码:0(可解析,不携带状态语义);main agent 始终读 stdout JSON。

### 3.4 `CLAUDE.md` 修改

**Hard Constraints 新增第 9 条:**
> 9. main agent 不得自行决定"任务完成"。epoch 间是否继续仅由 `tools/check_stop_conditions.py` 的 `should_stop` 字段决定。除非该工具返回 `true`,main agent **不得**向用户返回最终汇报消息。

**Forbidden Actions 新增一条:**
> - 不得在没有运行 `check_stop_conditions.py` 的情况下结束本轮会话(Ctrl+C 与用户主动中断不在此列)。

**状态机 `reporting` 阶段重写为:**

```
phase: reporting
  python tools/summarize_results.py --state-dir state --artifacts-dir artifacts
  python tools/generate_report.py --output artifacts/reports/epoch_<n>.html
  python tools/update_stagnation.py
  result = python tools/check_stop_conditions.py
  打印一行进度: "=== Epoch <n> done | best Δ=X% SNR=Y | stagnation k/K | <continuing|stopping: reason> ==="
  if result.should_stop:
      用一段简短文本告知用户终止原因与最终最佳栈,本轮会话结束
  else:
      epoch_id += 1
      phase = planning
      原子更新 state/run_state.json
      立即按 planning 状态机分发 plan,不向用户返回最终消息
```

### 3.5 进度可见性

- 所有 subagent dispatch、tool 调用、state 写入在终端持续流式输出 —— 进度天然可见。
- 每个 epoch 边界额外打印一行 banner(见 3.4),便于 `grep`。
- 中断方式:Ctrl+C 立即停;或编辑 `state/run_state.json.stop_conditions.manual_stop = true` 等下个 epoch 边界优雅停。

## 4. 涉及变更清单

| 文件 | 变更 |
|---|---|
| `state/run_state.json` | 新增 `stop_conditions`、`stagnation_tracking` 两个对象(初始值见 §3.1) |
| `tools/update_stagnation.py` | 新增 |
| `tools/check_stop_conditions.py` | 新增 |
| `CLAUDE.md` | Hard Constraints +1 条;Forbidden Actions +1 条;状态机 `reporting` 段重写 |

## 5. 测试 / 验证

- **单元**:对 `check_stop_conditions.py` 覆盖四条优先级分支(manual / max / stagnation / continue)。
- **单元**:对 `update_stagnation.py` 覆盖三种情况:首轮、改进达阈值、未达阈值。
- **集成**:构造一个 `run_state.json`,`epoch_id=9, max_epochs=10`,跑一个 mock reporting,确认 banner 打印 `continuing`、第 10 轮后打印 `stopping: max_epochs`。
- **手工**:把 `manual_stop` 在跑动中改 `true`,确认下一个 epoch 边界优雅退出。

## 6. 风险与缓解

| 风险 | 缓解 |
|---|---|
| 长会话累积 token | 主流程通过 state 文件持久化,不依赖 in-context 历史;长会话仍可能撞 token 上限 → 用户可在任意 epoch 边界用 `manual_stop` 退出后开新 session 续跑(state 自然恢复) |
| stagnation 阈值太松 → 跑不停 | `max_epochs` 始终是硬上限兜底 |
| stagnation 阈值太紧 → 错失非单调改进 | `improvement_min_delta_pct` 与 `improvement_min_snr` 都可在 `stop_conditions` 调,默认偏松(0.5pct / SNR 1.5) |
| main agent 忘了运行 `check_stop_conditions.py` | Hard Constraint #9 + Forbidden Actions 双向硬约束;状态机示例代码里固定写出该步骤 |

## 7. 与 search-tree spec 的边界

| 维度 | 本 spec(epoch loop) | search-tree spec(family search) |
|---|---|---|
| 计数对象 | `all_time_best_stack` 是否被刷新 | `(family, parent)` 是否产出新 promising patch |
| 触发动作 | 终止整个 main agent 会话 | 把单条 family 标记 exhausted,plan 阶段不再选 |
| 配置位置 | `run_state.stop_conditions` | `run_state.budgets.stagnation_K_*` |
| 状态文件 | `run_state.stagnation_tracking` | `state/stagnation.json` |

二者并存,语义不冲突。
