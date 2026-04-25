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
