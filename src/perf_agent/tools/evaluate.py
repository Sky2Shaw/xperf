"""Run compile/correctness/perf for a patch via configured shell commands."""
from __future__ import annotations

import json
import re
import statistics
import subprocess
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel

from perf_agent.models.eval import (
    CorrectnessResult,
    EvalResult,
    PerformanceResult,
    TargetMetricResult,
)
from perf_agent.models.task_packet import EvalTask, load_task_packet
from perf_agent.tools._cmd_render import render as _render


class EvalConfig(BaseModel):
    compile_cmd: str = ""
    correctness_cmd: str = ""
    perf_cmd: str = ""
    perf_output_parser: Literal["json", "regex"] = "json"
    perf_output_field: str = "p50_us"
    perf_output_regex: str = r"p50_us=([0-9.]+)"
    noise_threshold_pct: float = 5.0


def _load_eval_task(task_file: Path) -> EvalTask:
    packet = load_task_packet(json.loads(task_file.read_text()))
    if not isinstance(packet, EvalTask):
        raise TypeError(f"expected EvalTask, got {type(packet).__name__}")
    return packet


def _run(cmd: str, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        proc = subprocess.run(cmd, shell=True, stdout=log, stderr=subprocess.STDOUT)
    return proc.returncode


def _parse_perf(stdout: str, cfg: EvalConfig) -> float:
    if cfg.perf_output_parser == "json":
        data = json.loads(stdout)
        return float(data[cfg.perf_output_field])
    m = re.search(cfg.perf_output_regex, stdout)
    if not m:
        raise ValueError(f"perf regex {cfg.perf_output_regex!r} did not match output")
    return float(m.group(1))


def _measure_once(cmd: str, cfg: EvalConfig) -> float:
    proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=True)
    return _parse_perf(proc.stdout, cfg)


def _write_failure(out: Path, step: str, returncode: int, log_path: Path) -> None:
    failure_path = out.with_suffix(".failure.json")
    stderr_tail = ""
    if log_path.is_file():
        stderr_tail = "\n".join(log_path.read_text().splitlines()[-20:])
    failure_path.write_text(json.dumps({
        "step": step, "returncode": returncode,
        "log_path": str(log_path), "stderr_tail": stderr_tail,
    }, indent=2))


def run_evaluation(
    *,
    task_file: Path,
    config_file: Path,
    logs_dir: Path,
    repeat: int = 7,
    warmup: int = 3,
) -> None:
    task = _load_eval_task(task_file)
    cfg = EvalConfig.model_validate(yaml.safe_load(config_file.read_text()))
    out = Path(task.outputs.eval_result)
    out.parent.mkdir(parents=True, exist_ok=True)

    ctx = {
        "worktree": task.worktree, "benchmark_case": task.benchmark_case,
        "repeat": repeat, "warmup": warmup, "patch_id": task.patch_id,
    }

    logs: dict[str, str] = {"compile_log": "", "correctness_log": "", "perf_log": ""}

    compile_status: Literal["pass", "fail", "skipped"] = "skipped"
    if task.run_compile:
        log = logs_dir / f"{task.patch_id}_compile.log"
        rc = _run(_render(cfg.compile_cmd, ctx), log)
        compile_status = "pass" if rc == 0 else "fail"
        logs["compile_log"] = str(log)
        if rc != 0:
            _write_eval_failure(out, task, compile_status, "fail", logs)
            _write_failure(out, "compile", rc, log)
            return

    correctness_status: Literal["pass", "fail", "skipped"] = "skipped"
    guard_results: dict[str, Literal["pass", "fail", "skipped"]] = {}
    if task.run_correctness:
        log = logs_dir / f"{task.patch_id}_correctness.log"
        rc = _run(_render(cfg.correctness_cmd, ctx), log)
        correctness_status = "pass" if rc == 0 else "fail"
        logs["correctness_log"] = str(log)
        for case in task.guard_cases:
            guard_log = logs_dir / f"{task.patch_id}_correctness_{case}.log"
            guard_ctx = {**ctx, "benchmark_case": case}
            grc = _run(_render(cfg.correctness_cmd, guard_ctx), guard_log)
            guard_results[case] = "pass" if grc == 0 else "fail"
        if rc != 0:
            _write_eval_failure(out, task, compile_status, correctness_status, logs, guard_results)
            _write_failure(out, "correctness", rc, log)
            return

    if task.run_perf:
        samples: list[float] = []
        log = logs_dir / f"{task.patch_id}_perf.log"
        try:
            for _ in range(repeat):
                samples.append(_measure_once(_render(cfg.perf_cmd, ctx), cfg))
            log.write_text(json.dumps(samples))
            mean_us = statistics.mean(samples)
            std_us = statistics.pstdev(samples) if len(samples) > 1 else 0.0
            noise_pct = (std_us / mean_us * 100.0) if mean_us > 0 else 0.0
        except Exception as exc:  # noqa: BLE001
            log.write_text(f"perf failed: {exc}")
            _write_eval_failure(out, task, compile_status, correctness_status, logs, guard_results)
            _write_failure(out, "perf", -1, log)
            return
        logs["perf_log"] = str(log)
    else:
        mean_us = 0.0
        noise_pct = 0.0

    baseline_us = mean_us
    delta_pct = 0.0
    if task.compare_to and task.run_perf:
        baseline_data = json.loads(Path(task.compare_to).read_text())
        baseline_us = float(baseline_data["performance"]["candidate_us"])
        delta_pct = (mean_us - baseline_us) / baseline_us * 100.0 if baseline_us else 0.0

    result = EvalResult(
        patch_id=task.patch_id, direction=task.direction,
        compile=compile_status,
        correctness=CorrectnessResult(
            primary_case=correctness_status,
            guard_cases=guard_results,
        ),
        performance=PerformanceResult(
            baseline_us=baseline_us, candidate_us=mean_us, delta_pct=delta_pct,
            repeat=repeat if task.run_perf else 0,
            warmup=warmup if task.run_perf else 0,
            metric=cfg.perf_output_field, noise_level_pct=noise_pct,
        ),
        target_metric=TargetMetricResult(
            name="scalar_cycles",
            static_delta_pct="not_analyzed",
            profile_delta_pct="not_profiled",
        ),
        side_effects={},
        logs=logs,
    )
    out.write_text(result.model_dump_json(indent=2))


def _write_eval_failure(
    out: Path, task: EvalTask,
    compile_status: Literal["pass", "fail", "skipped"],
    correctness_status: Literal["pass", "fail", "skipped"],
    logs: dict[str, str],
    guard_results: dict[str, Literal["pass", "fail", "skipped"]] | None = None,
) -> None:
    """Write a partial EvalResult so judge can still see what happened."""
    result = EvalResult(
        patch_id=task.patch_id, direction=task.direction,
        compile=compile_status,
        correctness=CorrectnessResult(
            primary_case=correctness_status, guard_cases=guard_results or {},
        ),
        performance=PerformanceResult(
            baseline_us=0.0, candidate_us=0.0, delta_pct=0.0,
            repeat=0, warmup=0, metric="none", noise_level_pct=0.0,
        ),
        target_metric=TargetMetricResult(
            name="scalar_cycles", static_delta_pct="not_analyzed",
            profile_delta_pct="not_profiled",
        ),
        side_effects={}, logs=logs,
    )
    out.write_text(result.model_dump_json(indent=2))
