"""Multi-direction diagnosis assembler. V1: only scalar contributes data."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Literal

from perf_agent.models.diagnosis import Diagnosis, DirectionDiagnosis
from perf_agent.models.common import Direction
from perf_agent.models.task_packet import DiagnoseTask, load_task_packet
from perf_agent.tools.analyze_scalar import analyze_file


ALL_DIRECTIONS: list[Direction] = list(Direction)

DirectionScore = float | Literal["not_enabled"]


def run_diagnosis(*, task_file: Path) -> None:
    packet = load_task_packet(json.loads(task_file.read_text()))
    if not isinstance(packet, DiagnoseTask):
        raise TypeError(f"expected DiagnoseTask, got {type(packet).__name__}")

    enabled = set(packet.enabled_directions)

    direction_scores: dict[str, DirectionScore] = {}
    directions_data: dict[Direction, DirectionDiagnosis] = {}

    if Direction.SCALAR in enabled:
        merged: DirectionDiagnosis | None = None
        for ef in packet.entry_files:
            dd = analyze_file(Path(ef))
            if merged is None:
                merged = dd
            else:
                merged = merged.model_copy(update={
                    "regions": merged.regions + dd.regions,
                    "metrics": {k: int(merged.metrics.get(k, 0)) + int(dd.metrics.get(k, 0))
                                for k in set(merged.metrics) | set(dd.metrics)},
                    "score": min(1.0, max(merged.score, dd.score)),
                })
        assert merged is not None
        directions_data[Direction.SCALAR] = merged
        direction_scores["scalar"] = merged.score

    for dir_ in ALL_DIRECTIONS:
        if dir_ not in enabled:
            direction_scores[dir_.value] = "not_enabled"

    dominant: Direction | Literal["unknown"]
    if directions_data:
        dominant = max(directions_data.items(), key=lambda kv: kv[1].score)[0]
    else:
        dominant = "unknown"

    diag = Diagnosis(
        diagnosis_id=Path(packet.output_file).stem,
        enabled_directions=packet.enabled_directions,
        dominant_direction=dominant,
        direction_scores=direction_scores,
        directions=directions_data,
    )

    out = Path(packet.output_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(diag.model_dump_json(indent=2))

    summary = {
        "diagnosis_id": diag.diagnosis_id,
        "dominant_direction": diag.dominant_direction,
        "direction_scores": diag.direction_scores,
        "top_regions": [
            {"name": r.name, "score": r.score, "candidate_actions": r.candidate_actions}
            for dd in diag.directions.values() for r in sorted(dd.regions, key=lambda x: -x.score)[:3]
        ],
    }
    summary_path = out.with_name(out.stem + "_summary.json")
    summary_path.write_text(json.dumps(summary, indent=2))
