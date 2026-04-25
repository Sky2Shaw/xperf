"""CLI: evaluate_patch."""
from __future__ import annotations

from pathlib import Path

import typer

from perf_agent.tools.evaluate import run_evaluation

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    task: Path = typer.Option(..., exists=True, dir_okay=False),  # noqa: B008
    config: Path = typer.Option(Path("config/eval_config.yaml"), "--config"),  # noqa: B008
    logs_dir: Path = typer.Option(Path("artifacts/logs"), "--logs-dir"),  # noqa: B008
    repeat: int = typer.Option(7, "--repeat"),  # noqa: B008
    warmup: int = typer.Option(3, "--warmup"),  # noqa: B008
) -> None:
    run_evaluation(task_file=task, config_file=config, logs_dir=logs_dir,
                   repeat=repeat, warmup=warmup)
    typer.echo("evaluation complete; result at task.outputs.eval_result")


if __name__ == "__main__":
    app()
