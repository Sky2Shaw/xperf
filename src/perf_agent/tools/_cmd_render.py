"""Shared shell-command template rendering for evaluate/profile adapters.

Both `evaluate.py` and `profile.py` build shell commands from strings in
`config/*.yaml` that contain `{worktree}`, `{benchmark_case}`, etc. placeholders.
Rendering is centralized here so the allowed variable set and quoting rules
stay in sync.
"""
from __future__ import annotations

import shlex
from typing import Any

ALLOWED_TEMPLATE_VARS = {"worktree", "benchmark_case", "repeat", "warmup", "patch_id"}


def render(cmd: str, ctx: dict[str, Any]) -> str:
    """Format `cmd` with values from `ctx` after shell-quoting each value.

    Only keys in `ALLOWED_TEMPLATE_VARS` are substituted; others are dropped.
    """
    safe_ctx = {k: shlex.quote(str(v)) for k, v in ctx.items() if k in ALLOWED_TEMPLATE_VARS}
    return cmd.format(**safe_ctx)
