"""Render an HTML status report from state files."""
from __future__ import annotations

import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from perf_agent.models.state import (
    FamilyRegistry,
    PatchRegistry,
    RunState,
    StackRegistry,
    SummaryLatest,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATE_DIR = REPO_ROOT / "templates"


def generate_report(*, state_dir: Path, artifacts_dir: Path, output: Path) -> None:
    run_state = RunState.model_validate(json.loads((state_dir / "run_state.json").read_text()))
    summary = SummaryLatest.model_validate(json.loads((state_dir / "summary_latest.json").read_text()))
    families = FamilyRegistry.model_validate(json.loads((state_dir / "family_registry.json").read_text()))
    patches = PatchRegistry.model_validate(json.loads((state_dir / "patch_registry.json").read_text()))
    stacks_data = json.loads((state_dir / "stack_registry.json").read_text() or "{}")
    stacks = StackRegistry.model_validate(stacks_data)

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html"]),
    )
    template = env.get_template("report.html.j2")
    html = template.render(
        run_state=run_state, summary=summary,
        families=families.root, patches=patches.root, stacks=stacks.root,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html)
