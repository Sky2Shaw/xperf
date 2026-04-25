"""CLI: search_tree (stagnation portion in M2; tree ops in M3)."""
from __future__ import annotations

import json
from enum import Enum
from pathlib import Path

import typer

from perf_agent.tools.search_tree import (
    close_node,
    inc_stagnation,
    insert_node,
    prune_node,
    rebuild_stagnation,
    reset_stagnation,
    select_frontier,
    update_v,
)

app = typer.Typer(no_args_is_help=True)


class IncKind(str, Enum):
    rewrite_fail = "rewrite_fail"
    perf_no_best = "perf_no_best"


def _emit(res: dict) -> None:
    """Print structured JSON result and exit non-zero on failure."""
    typer.echo(json.dumps(res))
    if not res.get("ok", True):
        raise typer.Exit(code=1)


def _safe_call(fn, **kwargs):
    """Run fn; on exception emit a structured failure envelope."""
    try:
        return fn(**kwargs)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__, "message": str(exc)}


@app.command("inc-stagnation")
def cmd_inc_stagnation(
    store: Path = typer.Option(Path("state/stagnation.json"), "--store"),  # noqa: B008
    kind: IncKind = typer.Option(..., "--kind"),  # noqa: B008
    family: str = typer.Option(..., "--family"),
    parent: str = typer.Option(..., "--parent"),
    k_rewrite: int = typer.Option(..., "--K-rewrite"),
    k_perf: int = typer.Option(..., "--K-perf"),
    round_n: int = typer.Option(..., "--round"),
    J: float | None = typer.Option(None, "--J"),  # noqa: B008
) -> None:
    res = _safe_call(inc_stagnation, store_path=store, kind=kind.value,
                     family_id=family, parent_patch_id=parent,
                     K_rewrite=k_rewrite, K_perf=k_perf,
                     round_n=round_n, J=J)
    _emit(res)


@app.command("reset-stagnation")
def cmd_reset(
    store: Path = typer.Option(Path("state/stagnation.json"), "--store"),  # noqa: B008
    family: str = typer.Option(..., "--family"),
    parent: str = typer.Option(..., "--parent"),
    J: float = typer.Option(..., "--J"),
    round_n: int = typer.Option(..., "--round"),
) -> None:
    res = _safe_call(reset_stagnation, store_path=store, family_id=family,
                     parent_patch_id=parent, J=J, round_n=round_n)
    _emit(res)


@app.command("rebuild-stagnation")
def cmd_rebuild(
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),  # noqa: B008
    store: Path = typer.Option(Path("state/stagnation.json"), "--store"),  # noqa: B008
) -> None:
    res = _safe_call(rebuild_stagnation, state_dir=state_dir, store_path=store)
    _emit(res)


@app.command("insert")
def cmd_insert(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    parent_node: str = typer.Option(..., "--parent-node"),
    family: str = typer.Option(..., "--family"),
    parent: str = typer.Option(..., "--parent"),
    intent: str = typer.Option(..., "--intent"),
    V: float = typer.Option(..., "--V"),
    round_n: int = typer.Option(..., "--round"),
) -> None:
    res = _safe_call(insert_node, tree_path=tree, parent_node_id=parent_node,
                     family_id=family, parent_patch_id=parent,
                     intent=intent, V=V, round_n=round_n)
    _emit(res)


@app.command("update")
def cmd_update(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    node: str = typer.Option(..., "--node"),
    V: float = typer.Option(..., "--V"),
    round_n: int = typer.Option(..., "--round"),
) -> None:
    res = _safe_call(update_v, tree_path=tree, node_id=node, V=V, round_n=round_n)
    _emit(res)


@app.command("prune")
def cmd_prune(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    node: str = typer.Option(..., "--node"),
    reason: str = typer.Option(..., "--reason"),
) -> None:
    res = _safe_call(prune_node, tree_path=tree, node_id=node, reason=reason)
    _emit(res)


@app.command("close")
def cmd_close(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    node: str = typer.Option(..., "--node"),
    patch_id: str = typer.Option(..., "--patch-id"),
    J: float = typer.Option(..., "--J"),
) -> None:
    res = _safe_call(close_node, tree_path=tree, node_id=node,
                     patch_id=patch_id, J=J)
    _emit(res)


@app.command("select")
def cmd_select(
    tree: Path = typer.Option(Path("state/search_tree.json"), "--tree"),  # noqa: B008
    stagnation: Path = typer.Option(Path("state/stagnation.json"), "--stagnation"),  # noqa: B008
    k_rewrite: int = typer.Option(..., "--K-rewrite"),
    k_perf: int = typer.Option(..., "--K-perf"),
    top: int = typer.Option(..., "--top"),
    direction: str | None = typer.Option(None, "--direction",  # noqa: B008
                                         help="Filter open nodes to one direction."),
    state_dir: Path = typer.Option(Path("state"), "--state-dir"),  # noqa: B008
) -> None:
    try:
        res = select_frontier(tree_path=tree, stagnation_path=stagnation,
                              K_rewrite=k_rewrite, K_perf=k_perf, top_n=top,
                              direction=direction, state_dir=state_dir)
        typer.echo(json.dumps(res))
    except Exception as exc:  # noqa: BLE001
        typer.echo(json.dumps({"ok": False, "error": type(exc).__name__,
                               "message": str(exc)}))
        raise typer.Exit(code=1) from exc


if __name__ == "__main__":
    app()
