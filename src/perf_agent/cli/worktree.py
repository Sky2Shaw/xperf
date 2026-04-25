"""CLI for worktree management."""
from __future__ import annotations

from pathlib import Path

import typer

from perf_agent.tools import worktree as wt

app = typer.Typer(no_args_is_help=True)


@app.command("create")
def cli_create(  # noqa: B008
    repo: Path = typer.Option(..., exists=True, file_okay=False),  # noqa: B008
    commit: str = typer.Option(...),  # noqa: B008
    worktree: Path = typer.Option(...),  # noqa: B008
    patch_id: str | None = typer.Option(None, "--patch-id"),  # noqa: B008
) -> None:
    wt.create(repo=repo, commit=commit, worktree=worktree, patch_id=patch_id)
    typer.echo(f"created worktree at {worktree}")


@app.command("list")
def cli_list(repo: Path = typer.Option(..., exists=True, file_okay=False)) -> None:  # noqa: B008
    for p in wt.list_worktrees(repo=repo):
        typer.echo(p)


@app.command("status")
def cli_status(worktree: Path = typer.Option(..., exists=True, file_okay=False)) -> None:  # noqa: B008
    typer.echo(wt.status(worktree=worktree).model_dump_json(indent=2))


@app.command("remove")
def cli_remove(  # noqa: B008
    worktree: Path = typer.Option(..., exists=True, file_okay=False),  # noqa: B008
    force: bool = typer.Option(False, "--force"),  # noqa: B008
) -> None:
    wt.remove(worktree=worktree, force=force)
    typer.echo(f"removed {worktree}")


if __name__ == "__main__":
    app()
