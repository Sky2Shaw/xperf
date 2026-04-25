"""Lightweight regex-based scalar overhead analyzer.

Known limits: regex-based; misses macro expansions and template code.
Future swap-in: tree-sitter via a `Tokenizer` protocol.
"""
from __future__ import annotations

import re
from pathlib import Path

from perf_agent.models.common import SourceLocation
from perf_agent.models.diagnosis import DirectionDiagnosis, Region

_FUNC_RE = re.compile(r"\b(?:inline\s+)?(?:void|int|float)\s+(\w+)\s*\([^)]*\)\s*\{", re.MULTILINE)
_FOR_RE = re.compile(r"\bfor\s*\(")
_IF_RE = re.compile(r"\bif\s*\(")
_TAIL_GUARD_RE = re.compile(r"\bif\s*\([^)]*\b(tail|remain|last)\b[^)]*\)")
_SYNC_RE = re.compile(r"\b(SyncAll|Barrier|WaitFlag|SetFlag)\b")
_ADDR_OPS_RE = re.compile(r"=\s*[^;]*[+\-*][^;]*;")
# Intrinsic / API call sites whose argument lists may carry scalar arithmetic.
# Matches DataCopy, Mul, Cast, Add, Exp, Sub, Set*, Copy*, Mte*, Pipe*, Softmax
# and any *Intrin* custom wrapper. The capture group is the argument list.
_INTRIN_CALL_RE = re.compile(
    r"\b(?:DataCopy|Mul|Cast|Add|Exp|Sub|Softmax|"
    r"Set\w*|Copy\w*|Mte\w*|Pipe\w*|\w*Intrin\w*)\s*\(([^;)]*)\)"
)
# Scalar arithmetic operators inside an arg list: * / + - % << >>.
# We deliberately ignore unary minus on a literal; a crude heuristic is fine
# at this stage — the rewrite agent does the real safety check.
_SCALAR_ARITH_IN_ARGS_RE = re.compile(r"[A-Za-z_0-9_\)\]]\s*(?:\*|/|\+|-|%|<<|>>)\s*[A-Za-z_0-9_\(]")


def _match_brace(text: str, open_idx: int) -> int:
    """Return index of matching closing brace for the '{' at open_idx."""
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(text) - 1


def _line_of(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


def analyze_file(path: Path) -> DirectionDiagnosis:
    text = path.read_text()
    regions: list[Region] = []

    for m in _FUNC_RE.finditer(text):
        func_name = m.group(1)
        body_start = m.end() - 1                # the '{' character
        body_end = _match_brace(text, body_start)
        body = text[body_start:body_end + 1]

        if not _FOR_RE.search(body):
            continue                            # only loop-bearing functions are regions

        addr = len(_ADDR_OPS_RE.findall(body))
        branch = len(_IF_RE.findall(body))
        loops = len(_FOR_RE.findall(body))
        tail = len(_TAIL_GUARD_RE.findall(body))
        sync = len(_SYNC_RE.findall(body))

        # intrinsic / API call sites whose args contain scalar arithmetic —
        # signal for the `precompute_intrinsic_args` action.
        intrin_call_count = 0
        scalar_arith_in_call_args = 0
        for call in _INTRIN_CALL_RE.finditer(body):
            intrin_call_count += 1
            if _SCALAR_ARITH_IN_ARGS_RE.search(call.group(1) or ""):
                scalar_arith_in_call_args += 1

        est_cycles = addr * 5 + branch * 2 + loops * 3 + sync * 4
        if est_cycles == 0:
            continue

        candidate: list[str] = []
        if addr >= 2:
            candidate += ["hoist_loop_invariant", "cache_common_offset"]
        if branch >= 2 or tail >= 1:
            candidate.append("merge_guard")
        if tail >= 1:
            candidate.append("simplify_tail_check")
        if sync >= 2:
            candidate.append("simplify_sync_sequence")
        if loops >= 2:
            candidate.append("reduce_loop_ctrl")
        if scalar_arith_in_call_args >= 1:
            candidate.append("precompute_intrinsic_args")

        regions.append(Region(
            name=func_name,
            score=min(1.0, est_cycles / 100.0),
            metrics={
                "est_cycles": est_cycles,
                "addr_calc_count": addr,
                "branch_count": branch,
                "loop_ctrl_count": loops,
                "tail_guard_count": tail,
                "sync_ctrl_count": sync,
                "intrin_call_count": intrin_call_count,
                "scalar_arith_in_call_args": scalar_arith_in_call_args,
            },
            source_locations=[SourceLocation(
                file=str(path), line_start=_line_of(text, body_start),
                line_end=_line_of(text, body_end),
            )],
            candidate_actions=candidate,
        ))

    totals: dict[str, int | float] = {
        "total_est_cycles": sum(int(r.metrics["est_cycles"]) for r in regions),
        "addr_calc_count": sum(int(r.metrics["addr_calc_count"]) for r in regions),
        "branch_count": sum(int(r.metrics["branch_count"]) for r in regions),
        "loop_ctrl_count": sum(int(r.metrics["loop_ctrl_count"]) for r in regions),
        "sync_ctrl_count": sum(int(r.metrics["sync_ctrl_count"]) for r in regions),
        "tail_guard_count": sum(int(r.metrics["tail_guard_count"]) for r in regions),
        "intrin_call_count": sum(int(r.metrics.get("intrin_call_count", 0)) for r in regions),
        "scalar_arith_in_call_args": sum(int(r.metrics.get("scalar_arith_in_call_args", 0)) for r in regions),
    }
    score = min(1.0, totals["total_est_cycles"] / 200.0) if regions else 0.0

    return DirectionDiagnosis(
        bottleneck_type="scalar_overhead",
        score=score,
        metrics=totals,
        regions=regions,
    )
