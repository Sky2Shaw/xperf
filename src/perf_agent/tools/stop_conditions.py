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
        if state.get("stagnation_tracking") is None:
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
            "next_epoch_id": None,
        }
    if epoch_id >= int(sc["max_epochs"]):
        return {
            "should_stop": True,
            "reason": f"max_epochs reached ({epoch_id}/{sc['max_epochs']})",
            "next_phase": "planning",
            "next_epoch_id": None,
        }
    if since >= int(sc["stagnation_epochs"]):
        return {
            "should_stop": True,
            "reason": f"stagnation_epochs reached ({since}/{sc['stagnation_epochs']})",
            "next_phase": "planning",
            "next_epoch_id": None,
        }
    return {
        "should_stop": False,
        "reason": "ok",
        "next_phase": "planning",
        "next_epoch_id": epoch_id + 1,
    }
