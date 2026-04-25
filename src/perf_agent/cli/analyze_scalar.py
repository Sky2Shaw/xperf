"""CLI: analyze_scalar."""
from __future__ import annotations
from pathlib import Path
import typer

from perf_agent.tools.analyze_scalar import analyze_file

app = typer.Typer(no_args_is_help=True)


@app.command()
def main(
    source_root: Path = typer.Option(..., "--source-root", exists=True, file_okay=False),  # noqa: B008
    entry_file: Path = typer.Option(..., "--entry-file", exists=True, dir_okay=False),  # noqa: B008
    output: Path = typer.Option(...),  # noqa: B008
) -> None:
    result = analyze_file(entry_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result.model_dump_json(indent=2))
    typer.echo(f"wrote {output}")


if __name__ == "__main__":
    app()
