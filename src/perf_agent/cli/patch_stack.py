"""CLI: apply_patch_stack."""
from __future__ import annotations

from pathlib import Path

import typer

from perf_agent.tools.patch_stack import apply_stack

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    stack: Path = typer.Option(..., exists=True, dir_okay=False),  # noqa: B008
    worktree: Path = typer.Option(..., exists=True, file_okay=False),  # noqa: B008
    patches_dir: Path = typer.Option(Path("artifacts/patches"), "--patches-dir"),  # noqa: B008
    dry_run: bool = typer.Option(False, "--dry-run"),  # noqa: B008
) -> None:
    apply_stack(stack_file=stack, worktree=worktree, patches_dir=patches_dir, dry_run=dry_run)
    typer.echo(f"{'dry-run ok' if dry_run else 'applied'} stack from {stack}")


if __name__ == "__main__":
    app()
