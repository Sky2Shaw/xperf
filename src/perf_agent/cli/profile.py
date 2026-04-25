"""CLI: profile_kernel."""
from __future__ import annotations

from pathlib import Path

import typer

from perf_agent.tools.profile import run_profile

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    task: Path = typer.Option(..., exists=True, dir_okay=False),  # noqa: B008
    config: Path = typer.Option(Path("config/profile_config.yaml"), "--config"),  # noqa: B008
    output: Path = typer.Option(...),  # noqa: B008
) -> None:
    run_profile(task_file=task, config_file=config, output=output)
    typer.echo(f"profile summary at {output}")


if __name__ == "__main__":
    app()
