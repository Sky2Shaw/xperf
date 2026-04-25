"""Recovery scan: detect task packets whose declared outputs do not exist yet.

Used by the Main Agent on restart (per CLAUDE.md §Recovery Protocol) to
identify subagent tasks that were dispatched but did not complete.
"""
from __future__ import annotations

import json
from pathlib import Path


def _output_paths(packet_data: dict[str, object]) -> list[str]:
    """Extract all declared output paths from a packet dict, across packet types."""
    paths: list[str] = []
    # DiagnoseTask
    if "output_file" in packet_data:
        paths.append(str(packet_data["output_file"]))
    # PlanTask
    if "output_plan" in packet_data:
        paths.append(str(packet_data["output_plan"]))
    # JudgeTask
    if "output_judgment" in packet_data:
        paths.append(str(packet_data["output_judgment"]))
    # RewriteTask / EvalTask (nested `outputs` dict)
    outputs = packet_data.get("outputs")
    if isinstance(outputs, dict):
        paths.extend(str(v) for v in outputs.values() if isinstance(v, str))
    return paths


def find_incomplete_packets(run_dir: Path) -> list[Path]:
    """Return packet file paths whose declared output(s) do not yet exist.

    A packet is "incomplete" when at least one of its declared output paths
    is not a file. Packets with no declared outputs are skipped (never
    treated as incomplete).

    `run_dir` is the project root; packets are discovered under
    `run_dir/task_packets/**/*.json`.
    """
    incomplete: list[Path] = []
    packets_root = run_dir / "task_packets"
    if not packets_root.is_dir():
        return incomplete
    for p in sorted(packets_root.rglob("*.json")):
        try:
            data = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        outs = _output_paths(data)
        if not outs:
            continue
        if any(not Path(o).is_file() for o in outs):
            incomplete.append(p)
    return incomplete
