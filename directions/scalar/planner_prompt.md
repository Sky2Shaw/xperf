# Scalar Direction — Planner Guidance

Apply when scalar is the selected direction.

Selection threshold:
- Choose scalar only if direction_scores.scalar >= 0.6, otherwise selection_reason
  must explicitly justify the deviation.

Family naming:
- Use snake_case `scalar_<bottleneck-keyword>_v<n>`, e.g. `scalar_reduce_addr_calc_v1`.

Family composition:
- Multiple actions targeting the same region MAY belong to one family.
- Actions targeting different regions MUST be split into separate families.

V1 forbidden:
- Do not propose anything in `forbidden_changes` from direction.json.
- Do not propose tiling/layout/parallel/buffer changes even if they look beneficial.

Family heuristics (selection cues — not exhaustive):
- `hoist_loop_invariant` / `cache_common_offset`: high `addr_calc_count`,
  repeated offset expressions in a hot region.
- `merge_guard` / `simplify_tail_check`: high `branch_count` /
  `tail_guard_count` with statically derivable predicates.
- `simplify_sync_sequence`: high `sync_ctrl_count` with no real dependency
  switch between adjacent syncs.
- `reduce_loop_ctrl`: high `loop_ctrl_count` with statically known bounds.
- `precompute_intrinsic_args`: propose when profile shows high
  `aiv_scalar_ratio` or `aic_scalar_ratio` AND the static scalar score
  alone does not explain it (i.e. profiled scalar pipe pressure exceeds
  what the regex-based static analyzer attributes to addr/branch/loop/sync).
  Suggested family id: `scalar_precompute_intrinsic_args_v1`.
  Target call sites: DataCopy, Mul, Cast, Add, Exp, Sub, Set*, Copy*,
  Mte*, Pipe*, Softmax wrappers, and any custom intrinsic wrapper whose
  argument list contains `* / + - % << >>`. Composes well with hoist /
  CSE families because it touches the instruction immediately before the
  call rather than the loop body shape.
