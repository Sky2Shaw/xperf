"""CLI: generate_report."""
from __future__ import annotations

from pathlib import Path

import typer

from perf_agent.tools.report import generate_report

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),  # noqa: B008
    artifacts_dir: Path = typer.Option(Path("artifacts"), "--artifacts-dir"),  # noqa: B008
    output: Path = typer.Option(Path("artifacts/reports/report.html"), "--output"),  # noqa: B008
) -> None:
    generate_report(state_dir=state_dir, artifacts_dir=artifacts_dir, output=output)
    typer.echo(f"report at {output}")


if __name__ == "__main__":
    app()
