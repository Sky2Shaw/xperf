# Scalar Rewrite Rules

Allowed actions: hoist_loop_invariant, cache_common_offset, merge_guard,
simplify_tail_check, simplify_sync_sequence, reduce_loop_ctrl,
precompute_intrinsic_args.

General rules:
1. Preserve algorithm semantics.
2. Do not change tiling, layout, or parallel mapping.
3. Only change local scalar/control/address-computation code.
4. Prefer introducing local const variables over broad refactors.
5. Avoid increasing live ranges too much.
6. If tail behavior differs across branches, do not merge guards unless clearly equivalent.
7. If event ordering is involved, preserve ordering unless the patch spec explicitly targets sync simplification.

precompute_intrinsic_args specifics:
- Target intrinsic / API call sites (DataCopy, Mul, Cast, Add, Exp, Sub,
  Set*, Copy*, Mte*, Pipe*, Softmax, and any custom wrapper) where one or
  more arguments contain scalar arithmetic operators (`*`, `/`, `+`, `-`,
  `%`, `<<`, `>>`).
- Hoist the sub-expression into a local `const` declared immediately before
  the call, then pass the local. Do this even when the expression is used
  only once and is not a loop invariant — the goal is to make the call
  site's argument evaluation pure-register so the issue slot does not stall
  on the scalar pipe.
- Do NOT change the call signature, the intrinsic name, or the order of
  intrinsic calls.
- Cap new local consts per scope at ~3 to avoid register spill. If more
  candidates exist in one scope, prefer the highest-frequency call sites
  (tight inner loops, PreloadPipeline, main attention compute).
- Do not hoist anything with a side effect (function call, address-of with
  observable mutation). Only pure scalar arithmetic.
