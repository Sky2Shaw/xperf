"""Load direction plugins from directions/<name>/."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from perf_agent.models.common import Direction


class ActionSpec(BaseModel):
    applies_when: list[str]
    expected_effect: dict[str, str]
    risks: list[str]
    composability: Literal["low", "medium", "high"]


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

    model_config = {"arbitrary_types_allowed": True}


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ROOT = REPO_ROOT / "directions"


def load_direction(name: str, root: Path = DEFAULT_ROOT) -> DirectionPlugin:
    base = root / name
    direction_file = base / "direction.json"
    if not direction_file.is_file():
        raise FileNotFoundError(f"direction.json not found at {direction_file}")
    actions_file = base / "actions.json"
    if not actions_file.is_file():
        raise FileNotFoundError(f"actions.json not found at {actions_file}")

    direction_data = json.loads(direction_file.read_text())
    actions_data = json.loads(actions_file.read_text())

    extra = set(actions_data) - set(direction_data["allowed_actions"])
    if extra:
        raise ValueError(f"actions {sorted(extra)} not in allowed_actions for direction {name!r}")

    rewrite_path = base / "rewrite_rules.md"
    planner_path = base / "planner_prompt.md"
    judge_path = base / "judge_rules.md"
    for p in (rewrite_path, planner_path, judge_path):
        if not p.is_file():
            raise FileNotFoundError(f"missing {p}")

    return DirectionPlugin(
        direction=direction_data["direction"],
        enabled_in_v1=direction_data["enabled_in_v1"],
        target_metrics=direction_data["target_metrics"],
        allowed_actions=direction_data["allowed_actions"],
        forbidden_changes=direction_data["forbidden_changes"],
        actions={k: ActionSpec.model_validate(v) for k, v in actions_data.items()},
        rewrite_rules_path=rewrite_path,
        planner_prompt_path=planner_path,
        judge_rules_path=judge_path,
    )
