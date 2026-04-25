"""CLI: summarize_results."""
from __future__ import annotations

from pathlib import Path

import typer

from perf_agent.tools.summarize import (
    refresh_summary,
    update_registries_from_judgment,
    upsert_stack_in_registry,
)

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),  # noqa: B008
    artifacts_dir: Path = typer.Option(Path("artifacts"), "--artifacts-dir"),  # noqa: B008
    update_registries: bool = typer.Option(False, "--update-registries"),  # noqa: B008
    judgment: Path | None = typer.Option(None, "--judgment"),  # noqa: B008
    upsert_stack: Path | None = typer.Option(
        None, "--upsert-stack",
        help="Path to a StackSpec JSON; upsert it into state/stack_registry.json.",
    ),  # noqa: B008
    stack_status: str | None = typer.Option(
        None, "--stack-status",
        help="Override status for the upserted stack; patch-level statuses are "
             "mapped to stack-level (e.g. validated_local -> evaluated).",
    ),  # noqa: B008
) -> None:
    if update_registries:
        if judgment is None:
            raise typer.BadParameter("--judgment is required with --update-registries")
        update_registries_from_judgment(state_dir=state_dir, judgment_file=judgment)
        typer.echo(f"applied judgment {judgment}")
    elif upsert_stack is not None:
        record = upsert_stack_in_registry(
            state_dir=state_dir, stack_spec_file=upsert_stack, status=stack_status,
        )
        typer.echo(f"upserted stack {record.stack_id} (status={record.status})")
    else:
        refresh_summary(state_dir=state_dir, artifacts_dir=artifacts_dir)
        typer.echo("summary refreshed")


if __name__ == "__main__":
    app()
