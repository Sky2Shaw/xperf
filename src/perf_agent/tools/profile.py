"""Profile adapter — produces ProfileSummary from a configured backend."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel

from perf_agent.models.common import Direction
from perf_agent.tools._cmd_render import render as _render
from perf_agent.models.profile import (
    Confidence,
    ProfileSummary,
    TargetMetricDiff,
    Verdict,
)
from perf_agent.models.task_packet import EvalTask, load_task_packet


class ProfileConfig(BaseModel):
    profile_cmd: str = ""
    parser: Literal["ascend", "json_passthrough", "mock"] = "ascend"
    parser_module: str = ""
    mock_data: str = ""


def _load_eval_task(task_file: Path) -> EvalTask:
    packet = load_task_packet(json.loads(task_file.read_text()))
    if not isinstance(packet, EvalTask):
        raise TypeError(f"expected EvalTask, got {type(packet).__name__}")
    return packet


def _from_payload(
    payload: dict[str, Any], *, patch_id: str, direction: Direction, parser_status: str,
) -> ProfileSummary:
    return ProfileSummary(
        profile_id=f"{patch_id}_profile",
        patch_id=patch_id,
        direction=direction,
        path_cost_model=payload.get("path_cost_model", {}),
        target_metric_diff=TargetMetricDiff(**payload.get(
            "target_metric_diff",
            {"metric": "unknown", "baseline": 0.0, "candidate": 0.0, "delta_pct": 0.0},
        )),
        confidence=Confidence(**payload.get(
            "confidence",
            {"level": "low", "sample_count": 0,
             "noise_level_pct": 0.0, "is_statistically_significant": False},
        )),
        verdict=Verdict(**payload.get(
            "verdict",
            {"target_metric_improved": False,
             "target_hotspot_hit": False, "bottleneck_shift": "none"},
        )),
        parser_status=parser_status,  # type: ignore[arg-type]
    )


def run_profile(*, task_file: Path, config_file: Path, output: Path) -> None:
    task = _load_eval_task(task_file)
    cfg = ProfileConfig.model_validate(yaml.safe_load(config_file.read_text()))
    direction = task.profile_direction or task.direction

    if cfg.parser == "mock":
        payload = json.loads(Path(cfg.mock_data).read_text())
        summary = _from_payload(payload, patch_id=task.patch_id,
                                direction=direction, parser_status="ok")
    elif cfg.parser == "ascend":
        summary = _from_payload({}, patch_id=task.patch_id,
                                direction=direction, parser_status="not_implemented")
    elif cfg.parser == "json_passthrough":
        import subprocess
        ctx = {
            "worktree": task.worktree,
            "benchmark_case": task.benchmark_case,
            "repeat": 10,
            "warmup": 5,
            "patch_id": task.patch_id,
        }
        cmd = _render(cfg.profile_cmd, ctx)
        proc = subprocess.run(cmd, shell=True, capture_output=True,
                              text=True, check=True)
        payload = json.loads(proc.stdout)
        summary = _from_payload(payload, patch_id=task.patch_id,
                                direction=direction, parser_status="ok")
    else:
        raise ValueError(f"unknown parser {cfg.parser!r}")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(summary.model_dump_json(indent=2))
