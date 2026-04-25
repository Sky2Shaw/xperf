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
    assert out["best_delta_pct"] == -2.0
    assert out["epochs_since_improvement"] == 1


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


def test_update_stagnation_persists_to_disk(tmp_path):
    state_dir = _write_state(tmp_path, {
        "epoch_id": 3,
        "all_time_best_stack": {"stack_id": "s1", "delta_pct": -2.0, "snr": 1.7},
    })
    update_stagnation(state_dir)
    state = json.loads((state_dir / "run_state.json").read_text())
    assert state["stagnation_tracking"]["best_stack_id"] == "s1"
    assert state["stagnation_tracking"]["best_delta_pct"] == -2.0
    assert state["stagnation_tracking"]["epochs_since_improvement"] == 0
