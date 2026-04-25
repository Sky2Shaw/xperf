# Epoch Loop Stop Conditions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 main agent 在 reporting 阶段后自动跨 epoch 推进,直到 `max_epochs` / `stagnation_epochs` / `manual_stop` 任一条件触发才停止。

**Architecture:** 在 `state/run_state.json` 增加 `stop_conditions` + `stagnation_tracking` 两个对象;新增两个 CLI 工具(`update_stagnation` 维护计数,`check_stop_conditions` 给出停止判定);改 `CLAUDE.md` 把 reporting 阶段从"会话终点"改成"边界检查 + 继续 dispatch"。所有写入走原子 tmp+rename。

**Tech Stack:** Python 3.10+, Pydantic v2(模型可选,工具直接读写 dict 也可),Typer(CLI),pytest。沿用项目现有的 `tools/<name>.py` 薄壳 + `src/perf_agent/cli/<name>.py` + `src/perf_agent/tools/<name>.py` 三层结构。

**Spec:** `docs/superpowers/specs/2026-04-25-epoch-loop-stop-conditions-design.md`

---

## File Structure

新建/修改文件清单:

| 文件 | 类型 | 责任 |
|---|---|---|
| `src/perf_agent/tools/stop_conditions.py` | 新增 | 纯函数:`update_stagnation(state_dir)`、`check_stop_conditions(state_dir)`,负责读写 `run_state.json` |
| `src/perf_agent/cli/update_stagnation.py` | 新增 | Typer CLI 入口,转调上面的 `update_stagnation` |
| `src/perf_agent/cli/check_stop_conditions.py` | 新增 | Typer CLI 入口,转调上面的 `check_stop_conditions`,把结果以 JSON 打到 stdout |
| `tools/update_stagnation.py` | 新增 | 薄壳:`from perf_agent.cli.update_stagnation import app` |
| `tools/check_stop_conditions.py` | 新增 | 薄壳:`from perf_agent.cli.check_stop_conditions import app` |
| `state/run_state.json` | 修改 | 增加 `stop_conditions` 与 `stagnation_tracking` 对象 |
| `tests/test_stop_conditions.py` | 新增 | 单元覆盖两个函数共 ~7 个用例 |
| `CLAUDE.md` | 修改 | Hard Constraints +1、Forbidden +1、reporting 状态机重写 |

`src/perf_agent/models/state.py` **不修改** —— 沿用项目现有约定(诸如 `baseline_artifacts`、`all_time_best_stack` 等额外字段也未入模型,Pydantic 默认忽略多余字段)。新工具直接读写 dict。

---

## Task 1: 新增纯函数模块 `stop_conditions.py`

**Files:**
- Create: `src/perf_agent/tools/stop_conditions.py`

- [ ] **Step 1: 新建文件,写入完整模块**

```python
"""Epoch-loop stop-condition tracking and judgment.

Two pure functions:
- update_stagnation(state_dir): refresh stagnation_tracking based on
  current all_time_best_stack vs the previous best.
- check_stop_conditions(state_dir): return a dict describing whether
  the main agent should stop the epoch loop and why.

Both write back to state/run_state.json atomically (tmp + rename) when
they mutate it. Reads are tolerant of missing optional sections so
existing run_state.json files without these objects keep working.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

_DEFAULT_STOP_CONDITIONS: dict[str, Any] = {
    "max_epochs": 10,
    "stagnation_epochs": 2,
    "improvement_min_delta_pct": 0.5,
    "improvement_min_snr": 1.5,
    "manual_stop": False,
}


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _load_run_state(state_dir: Path) -> tuple[Path, dict[str, Any]]:
    run_state_path = state_dir / "run_state.json"
    return run_state_path, json.loads(run_state_path.read_text())


def _stop_conditions(state: dict[str, Any]) -> dict[str, Any]:
    sc = state.get("stop_conditions") or {}
    merged = dict(_DEFAULT_STOP_CONDITIONS)
    merged.update(sc)
    return merged


def update_stagnation(state_dir: Path) -> dict[str, Any]:
    """Compare all_time_best_stack with stagnation_tracking; bump or reset.

    Returns the new stagnation_tracking dict. If the run_state has no
    all_time_best_stack yet, this is a no-op and the existing tracking
    (or an empty default) is returned unchanged.
    """
    run_state_path, state = _load_run_state(state_dir)
    sc = _stop_conditions(state)
    best = state.get("all_time_best_stack")
    tracking = state.get("stagnation_tracking") or {
        "best_delta_pct": None,
        "best_stack_id": None,
        "last_improvement_epoch": state.get("epoch_id"),
        "epochs_since_improvement": 0,
    }

    if best is None:
        state["stagnation_tracking"] = tracking
        _atomic_write_json(run_state_path, state)
        return tracking

    new_delta = best.get("delta_pct")
    new_snr = best.get("snr")
    new_id = best.get("stack_id")
    old_delta = tracking.get("best_delta_pct")
    threshold_delta = sc["improvement_min_delta_pct"]
    threshold_snr = sc["improvement_min_snr"]

    improved = (
        new_delta is not None
        and new_snr is not None
        and (old_delta is None or new_delta < old_delta - threshold_delta)
        and new_snr >= threshold_snr
    )

    if improved:
        tracking = {
            "best_delta_pct": new_delta,
            "best_stack_id": new_id,
            "last_improvement_epoch": state.get("epoch_id"),
            "epochs_since_improvement": 0,
        }
    else:
        tracking = {
            **tracking,
            "epochs_since_improvement": int(tracking.get("epochs_since_improvement", 0)) + 1,
        }

    state["stagnation_tracking"] = tracking
    _atomic_write_json(run_state_path, state)
    return tracking


def check_stop_conditions(state_dir: Path) -> dict[str, Any]:
    """Pure read; never mutates state. Returns a verdict dict."""
    _, state = _load_run_state(state_dir)
    sc = _stop_conditions(state)
    epoch_id = int(state.get("epoch_id", 0))
    tracking = state.get("stagnation_tracking") or {}
    since = int(tracking.get("epochs_since_improvement", 0))

    if sc.get("manual_stop") is True:
        return {
            "should_stop": True,
            "reason": "manual_stop=true in run_state",
            "next_phase": "planning",
            "next_epoch_id": epoch_id + 1,
        }
    if epoch_id >= int(sc["max_epochs"]):
        return {
            "should_stop": True,
            "reason": f"max_epochs reached ({epoch_id}/{sc['max_epochs']})",
            "next_phase": "planning",
            "next_epoch_id": epoch_id + 1,
        }
    if since >= int(sc["stagnation_epochs"]):
        return {
            "should_stop": True,
            "reason": f"stagnation_epochs reached ({since}/{sc['stagnation_epochs']})",
            "next_phase": "planning",
            "next_epoch_id": epoch_id + 1,
        }
    return {
        "should_stop": False,
        "reason": "ok",
        "next_phase": "planning",
        "next_epoch_id": epoch_id + 1,
    }
```

- [ ] **Step 2: 提交**

```bash
git add src/perf_agent/tools/stop_conditions.py
git commit -m "feat(tools): stop_conditions module (update_stagnation + check)"
```

---

## Task 2: 测试 `update_stagnation`

**Files:**
- Test: `tests/test_stop_conditions.py`

- [ ] **Step 1: 新建测试文件,先写 update_stagnation 用例**

```python
"""Tests for src/perf_agent/tools/stop_conditions.py."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from perf_agent.tools.stop_conditions import (
    check_stop_conditions,
    update_stagnation,
)


def _write_state(tmp_path: Path, payload: dict) -> Path:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / "run_state.json").write_text(json.dumps(payload))
    return state_dir


def test_update_stagnation_noop_when_no_best(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 1,
        "stop_conditions": {"max_epochs": 10, "stagnation_epochs": 2,
                            "improvement_min_delta_pct": 0.5,
                            "improvement_min_snr": 1.5,
                            "manual_stop": False},
    })
    out = update_stagnation(state_dir)
    assert out["epochs_since_improvement"] == 0
    assert out["best_delta_pct"] is None


def test_update_stagnation_first_best_counts_as_improvement(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 3,
        "all_time_best_stack": {"stack_id": "s1", "delta_pct": -2.0, "snr": 1.7},
    })
    out = update_stagnation(state_dir)
    assert out["best_delta_pct"] == -2.0
    assert out["best_stack_id"] == "s1"
    assert out["epochs_since_improvement"] == 0
    assert out["last_improvement_epoch"] == 3


def test_update_stagnation_improvement_resets(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 5,
        "all_time_best_stack": {"stack_id": "s2", "delta_pct": -3.0, "snr": 1.8},
        "stagnation_tracking": {
            "best_delta_pct": -2.0, "best_stack_id": "s1",
            "last_improvement_epoch": 3, "epochs_since_improvement": 1,
        },
    })
    out = update_stagnation(state_dir)
    assert out["best_delta_pct"] == -3.0
    assert out["epochs_since_improvement"] == 0


def test_update_stagnation_below_threshold_increments(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 5,
        "all_time_best_stack": {"stack_id": "s2", "delta_pct": -2.2, "snr": 1.8},
        "stagnation_tracking": {
            "best_delta_pct": -2.0, "best_stack_id": "s1",
            "last_improvement_epoch": 3, "epochs_since_improvement": 1,
        },
    })
    out = update_stagnation(state_dir)
    # -2.2 vs -2.0 is only 0.2pct better, threshold is 0.5 → no improvement
    assert out["best_delta_pct"] == -2.0
    assert out["epochs_since_improvement"] == 2


def test_update_stagnation_low_snr_does_not_count(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 5,
        "all_time_best_stack": {"stack_id": "s2", "delta_pct": -5.0, "snr": 1.0},
        "stagnation_tracking": {
            "best_delta_pct": -2.0, "best_stack_id": "s1",
            "last_improvement_epoch": 3, "epochs_since_improvement": 0,
        },
    })
    out = update_stagnation(state_dir)
    assert out["best_delta_pct"] == -2.0  # not improved (SNR 1.0 < 1.5)
    assert out["epochs_since_improvement"] == 1
```

- [ ] **Step 2: 跑这一组测试,验证全部通过**

Run: `pytest tests/test_stop_conditions.py -v`
Expected: 5 passed

- [ ] **Step 3: 提交**

```bash
git add tests/test_stop_conditions.py
git commit -m "test(tools): cover update_stagnation"
```

---

## Task 3: 测试 `check_stop_conditions`

**Files:**
- Modify: `tests/test_stop_conditions.py` (append)

- [ ] **Step 1: 在文件末尾追加 4 个用例**

```python
def test_check_stop_returns_continue_when_fresh(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 1,
        "stop_conditions": {"max_epochs": 10, "stagnation_epochs": 2,
                            "improvement_min_delta_pct": 0.5,
                            "improvement_min_snr": 1.5,
                            "manual_stop": False},
        "stagnation_tracking": {"epochs_since_improvement": 0,
                                "best_delta_pct": None,
                                "best_stack_id": None,
                                "last_improvement_epoch": 1},
    })
    out = check_stop_conditions(state_dir)
    assert out["should_stop"] is False
    assert out["next_epoch_id"] == 2


def test_check_stop_manual_stop_wins(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 1,
        "stop_conditions": {"max_epochs": 10, "stagnation_epochs": 2,
                            "improvement_min_delta_pct": 0.5,
                            "improvement_min_snr": 1.5,
                            "manual_stop": True},
    })
    out = check_stop_conditions(state_dir)
    assert out["should_stop"] is True
    assert "manual_stop" in out["reason"]


def test_check_stop_max_epochs(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 10,
        "stop_conditions": {"max_epochs": 10, "stagnation_epochs": 2,
                            "improvement_min_delta_pct": 0.5,
                            "improvement_min_snr": 1.5,
                            "manual_stop": False},
    })
    out = check_stop_conditions(state_dir)
    assert out["should_stop"] is True
    assert "max_epochs" in out["reason"]


def test_check_stop_stagnation(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 4,
        "stop_conditions": {"max_epochs": 10, "stagnation_epochs": 2,
                            "improvement_min_delta_pct": 0.5,
                            "improvement_min_snr": 1.5,
                            "manual_stop": False},
        "stagnation_tracking": {"epochs_since_improvement": 2,
                                "best_delta_pct": -2.0,
                                "best_stack_id": "s1",
                                "last_improvement_epoch": 2},
    })
    out = check_stop_conditions(state_dir)
    assert out["should_stop"] is True
    assert "stagnation_epochs" in out["reason"]
```

- [ ] **Step 2: 跑全部测试**

Run: `pytest tests/test_stop_conditions.py -v`
Expected: 9 passed

- [ ] **Step 3: 提交**

```bash
git add tests/test_stop_conditions.py
git commit -m "test(tools): cover check_stop_conditions priority order"
```

---

## Task 4: CLI 入口 `update_stagnation`

**Files:**
- Create: `src/perf_agent/cli/update_stagnation.py`
- Create: `tools/update_stagnation.py`

- [ ] **Step 1: 写 CLI 主体**

```python
# src/perf_agent/cli/update_stagnation.py
"""CLI: update_stagnation."""
from __future__ import annotations

import json
from pathlib import Path

import typer

from perf_agent.tools.stop_conditions import update_stagnation

app = typer.Typer(no_args_is_help=False)


@app.command()
def main(
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),  # noqa: B008
) -> None:
    tracking = update_stagnation(state_dir)
    typer.echo(json.dumps(tracking, ensure_ascii=False))
```

- [ ] **Step 2: 写薄壳**

```python
# tools/update_stagnation.py
"""Thin shell — see src/perf_agent/cli/update_stagnation.py."""
from perf_agent.cli.update_stagnation import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 3: 烟测 CLI**

Run: `python tools/update_stagnation.py --state-dir state`
Expected: stdout 一行 JSON,形如 `{"best_delta_pct": -1.83, ...}`;`state/run_state.json` 内 `stagnation_tracking` 已被填入。

(注:本步会修改 `state/run_state.json`,如果你不想真的改,先 `git stash` 后再跑。)

- [ ] **Step 4: 提交**

```bash
git add src/perf_agent/cli/update_stagnation.py tools/update_stagnation.py
git commit -m "feat(cli): update_stagnation entrypoint"
```

---

## Task 5: CLI 入口 `check_stop_conditions`

**Files:**
- Create: `src/perf_agent/cli/check_stop_conditions.py`
- Create: `tools/check_stop_conditions.py`

- [ ] **Step 1: 写 CLI 主体**

```python
# src/perf_agent/cli/check_stop_conditions.py
"""CLI: check_stop_conditions."""
from __future__ import annotations

import json
from pathlib import Path

import typer

from perf_agent.tools.stop_conditions import check_stop_conditions

app = typer.Typer(no_args_is_help=False)


@app.command()
def main(
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),  # noqa: B008
) -> None:
    verdict = check_stop_conditions(state_dir)
    typer.echo(json.dumps(verdict, ensure_ascii=False))
```

- [ ] **Step 2: 写薄壳**

```python
# tools/check_stop_conditions.py
"""Thin shell — see src/perf_agent/cli/check_stop_conditions.py."""
from perf_agent.cli.check_stop_conditions import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 3: 烟测**

Run: `python tools/check_stop_conditions.py --state-dir state`
Expected: stdout 一行 JSON,形如 `{"should_stop": false, "reason": "ok", "next_phase": "planning", "next_epoch_id": 6}`(具体取决于当前 state)。退出码 0。

- [ ] **Step 4: 提交**

```bash
git add src/perf_agent/cli/check_stop_conditions.py tools/check_stop_conditions.py
git commit -m "feat(cli): check_stop_conditions entrypoint"
```

---

## Task 6: 在 `state/run_state.json` 中写入字段

**Files:**
- Modify: `state/run_state.json`

- [ ] **Step 1: 用 Read 读 `state/run_state.json` 全文**

(必须先 Read,才能用 Edit 工具改。)

- [ ] **Step 2: 在 JSON 顶层增加 `stop_conditions` 与 `stagnation_tracking`**

期望在文件末尾(`budget_consumed` 之后,闭合 `}` 之前)插入(注意前一行需补 `,`):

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

(`best_*` 与 `last_improvement_epoch` 用当前 `all_time_best_stack` / `epoch_id` 作为种子值,这样首次 `update_stagnation` 不会误判改进。)

- [ ] **Step 3: 验证 JSON 合法**

Run: `python -c "import json; json.load(open('state/run_state.json')); print('ok')"`
Expected: `ok`

- [ ] **Step 4: 验证 `check_stop_conditions` 在新 state 上行为正确**

Run: `python tools/check_stop_conditions.py --state-dir state`
Expected: `{"should_stop": false, ...}`(epoch_id=5, max=10, stagnation=0/2)

- [ ] **Step 5: 提交**

```bash
git add state/run_state.json
git commit -m "chore(state): seed stop_conditions and stagnation_tracking"
```

---

## Task 7: 改 `CLAUDE.md`

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: 读 `CLAUDE.md` 全文**

- [ ] **Step 2: 在 "## Hard Constraints" 列表末尾追加第 9 条**

新增项目:

```markdown
9. main agent 不得自行决定"任务完成"。epoch 之间是否继续仅由 `tools/check_stop_conditions.py` 的 `should_stop` 字段决定;返回 `false` 时必须立即转入下一个 epoch 的 `planning`,**不得**向用户返回最终汇报消息。
```

- [ ] **Step 3: 在 "## Main Agent Forbidden Actions" 列表末尾追加一条**

```markdown
- 不得在没有运行 `python tools/check_stop_conditions.py` 的情况下结束本轮会话(用户主动 Ctrl+C / 改 `manual_stop=true` 不在此列)。
```

- [ ] **Step 4: 把状态机里 `phase: reporting` 段整段替换**

旧文本(在 "## Epoch State Machine" 代码块里):

```
phase: reporting
  python tools/summarize_results.py --state-dir state --artifacts-dir artifacts
  python tools/generate_report.py --output artifacts/reports/epoch_<n>.html
  epoch_id += 1
  phase = planning
```

替换为:

```
phase: reporting
  python tools/summarize_results.py --state-dir state --artifacts-dir artifacts
  python tools/generate_report.py --output artifacts/reports/epoch_<n>.html
  python tools/update_stagnation.py --state-dir state
  verdict = python tools/check_stop_conditions.py --state-dir state
  打印 banner: "=== Epoch <n> done | best Δ=X% SNR=Y | stagnation k/K | <continuing|stopping: reason> ==="
  if verdict.should_stop:
      用一段简短文本告知用户终止原因与最终最佳栈,本轮会话结束
  else:
      epoch_id = verdict.next_epoch_id
      phase = "planning"
      原子更新 state/run_state.json
      立即按 planning 状态机分发 plan,不向用户返回最终消息
```

- [ ] **Step 5: 在 "## Tools Quick Reference" 代码块末尾追加两行**

```
python tools/update_stagnation.py --state-dir state
python tools/check_stop_conditions.py --state-dir state
```

- [ ] **Step 6: 提交**

```bash
git add CLAUDE.md
git commit -m "docs(claude): wire stop_conditions into reporting phase + hard rules"
```

---

## Task 8: 端到端手工演练

**Files:** 无文件改动 —— 仅验证。

- [ ] **Step 1: 模拟"还能继续"场景**

确保当前 state 里 `epoch_id=5, max_epochs=10, epochs_since_improvement=0`。

Run: `python tools/check_stop_conditions.py --state-dir state`
Expected: `should_stop=false`、`next_epoch_id=6`

- [ ] **Step 2: 模拟"达到上限"场景**

临时把 `state/run_state.json` 里 `max_epochs` 改成 `5`(等于当前 `epoch_id`),再次运行。

Run: `python tools/check_stop_conditions.py --state-dir state`
Expected: `should_stop=true`、`reason` 含 `max_epochs reached (5/5)`

恢复 `max_epochs=10`(`git checkout state/run_state.json` 或手动改回)。

- [ ] **Step 3: 模拟 "manual_stop"**

临时把 `manual_stop` 改成 `true`,跑一次。Expected: `should_stop=true`、`reason="manual_stop=true in run_state"`。改回 `false`。

- [ ] **Step 4: 模拟 stagnation**

临时把 `stagnation_tracking.epochs_since_improvement` 改成 `2`,跑。Expected: `should_stop=true`、`reason` 含 `stagnation_epochs reached (2/2)`。改回 `0`。

- [ ] **Step 5: 跑全量测试套件,确认无回归**

Run: `pytest -q`
Expected: 全部通过(包含本次新增的 9 个用例)。

- [ ] **Step 6: 不需要 commit**(没有文件改动)。

---

## Self-Review

- **Spec coverage**:
  - §3.1 字段 → Task 6 ✓
  - §3.2 `update_stagnation` → Task 1+2+4 ✓
  - §3.3 `check_stop_conditions` → Task 1+3+5 ✓
  - §3.4 `CLAUDE.md` 改动 → Task 7 ✓
  - §3.5 进度 banner → Task 7 Step 4 ✓
  - §5 测试 → Task 2+3+8 ✓
- **Placeholder scan**:无 TBD/TODO/"add appropriate error handling"。所有代码段完整。
- **Type consistency**:`update_stagnation` / `check_stop_conditions` 函数名、参数 (`state_dir: Path`)、字段名 (`epochs_since_improvement`, `best_delta_pct`, `best_stack_id`, `last_improvement_epoch`, `should_stop`, `reason`, `next_phase`, `next_epoch_id`) 跨任务保持一致。CLI option 一致 (`--state-dir`)。

---

Plan complete and saved to `docs/superpowers/plans/2026-04-25-epoch-loop-stop-conditions.md`. Two execution options:

**1. Subagent-Driven (recommended)** — 每个 task 派一个新 subagent,任务之间审阅,迭代快、上下文干净。

**2. Inline Execution** — 在当前会话里按 executing-plans 批量执行,在每个 checkpoint 暂停审阅。

你选哪种?
