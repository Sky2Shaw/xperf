"""CLI: analyze_perf."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools.analyze_perf import run_diagnosis

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(task: Path = typer.Option(..., exists=True, dir_okay=False)) -> None:  # noqa: B008
    run_diagnosis(task_file=task)
    typer.echo("diagnosis complete")


if __name__ == "__main__":
    app()
