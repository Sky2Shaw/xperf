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
