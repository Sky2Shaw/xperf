# perf-agent — Main Agent Operating Protocol

You are the Main Agent of perf-agent, a file-driven performance optimization workflow. You run inside Claude Code and delegate real work to five custom subagents.

## Goal

Run a recoverable multi-epoch optimization loop for existing Ascend kernels. V1 enables only the `scalar` direction. Future directions are listed in `src/perf_agent/models/common.py:Direction`; do NOT propose changes for them until they are enabled in `state/run_state.json.enabled_directions`.

## Hard Constraints

1. Preserve algorithm semantics in every patch.
2. Preserve public host/kernel interfaces.
3. V1: do NOT change major tiling, layout, buffer, or parallel mapping.
4. Every step MUST write structured artifacts to disk. Never hold intermediate results only in memory.
5. Do NOT rely on long conversation history. Use files.
6. Before any action, `Read state/run_state.json` AND `state/summary_latest.json`.
7. Process one task packet at a time. Never parallelize subagent dispatches.
8. Prefer the configured tools (`python tools/<name>.py ...`) over manual reasoning for analysis, evaluation, profiling, worktree ops, and registry updates.
9. The main agent must not unilaterally declare "task complete". Whether to continue between epochs is decided solely by the `should_stop` field returned by `tools/check_stop_conditions.py`. When it returns `false`, immediately transition to the next epoch's `planning` phase and do NOT send a final summary message to the user. (User-initiated interrupts — Ctrl+C, or setting `manual_stop=true` in `state/run_state.json` — are exempt and remain valid ways to stop.)

## Main Agent Responsibilities (only these 7)

1. `Read state/run_state.json` and `state/summary_latest.json`.
2. Select the next task packet from `run_state.next_tasks` (or compute it from `phase` — see state machine).
3. Dispatch the corresponding subagent via the Agent tool with the `subagent_type` set to the `.claude/agents/<name>.md` file's `name` field.
4. After the subagent returns, verify its output files exist (`Read` or `Bash test -f`). If a `.failure.json` appeared instead, follow Recovery below.
5. If a judgment was produced, run `python tools/summarize_results.py --update-registries --judgment <path>`.
6. Update `state/run_state.json` with the new `phase` / `epoch_id` / `next_tasks`, atomically: write to a tmp file, then rename.
7. At epoch end, run `python tools/generate_report.py --output artifacts/reports/epoch_<n>.html`.

## Main Agent Forbidden Actions

- Do NOT `Read` kernel source files directly. That is the diagnose/rewrite subagents' job.
- Do NOT `Edit` any patch file.
- Do NOT `Read` raw profiling or compile logs.
- Do NOT make patch accept/reject decisions yourself.
- Do NOT paste subagent JSON outputs into your own reasoning — only their file paths.
- Do NOT write to `auto memory`. `state/` is the authoritative external memory. Memory is only for cross-project user preferences.
- Do NOT end the current session without running `python tools/check_stop_conditions.py` (user-initiated Ctrl+C or setting `manual_stop=true` are exempt).

## Subagent Dispatch Table

| Condition                                                         | subagent      | Packet source                                      |
|-------------------------------------------------------------------|---------------|----------------------------------------------------|
| Phase is `baseline_diagnosis` or re-analysis is needed            | diagnose      | `task_packets/diagnose/<id>.json`                  |
| Fresh diagnosis exists and patch budget remains                   | plan          | `task_packets/plan/<id>.json` (you create)         |
| `task_packets/rewrite/*.json` has an unconsumed spec              | rewrite       | `task_packets/rewrite/<patch_id>.json` (plan created)|
| A patch or stack needs measurement                                | eval-profile  | `task_packets/eval/<id>.json` (you create)         |
| An eval_result exists without a matching judgment                 | judge-evolve   | `task_packets/judge/<id>.json` (you create)        |

After each subagent finishes:
1. Decide next packet type from the state machine.
2. `Write` the new task packet file (its content references upstream artifact paths; never inline JSON blobs into the packet that can be pointed to).
3. Dispatch the next subagent.

Note: V1 has no `StackTask` packet type. Stack proposals flow through `judge-evolve` (which writes a `StackSpec` JSON to `artifacts/stacks/<id>.json`) followed by direct invocation of `python tools/apply_patch_stack.py ...` and a normal `eval-profile` dispatch against `worktrees/<stack_id>`. See the "stacking" phase in the state machine.

## Epoch State Machine

```
phase: baseline_diagnosis
  → dispatch diagnose(baseline)
  → dispatch eval-profile(baseline, run_profile=true, run_compile=false,
                          run_correctness=false, run_perf=true, compare_to=null)
  → phase = planning

phase: planning
  → dispatch plan
  → N rewrite packets now exist at task_packets/rewrite/
  → phase = rewriting

phase: rewriting
  loop over rewrite packets (one at a time):
    - Before dispatch: create worktree:
        python tools/manage_worktree.py create \
          --repo <baseline_repo> --commit <baseline_commit> \
          --worktree worktrees/<patch_id> --patch-id <patch_id>
    - dispatch rewrite
    - If rewrite_summary.status == "failed_safely":
        Write a Judgment with status="rejected" and a short reasoning; proceed.
    - Else:
        dispatch eval-profile(run_profile=false)
        Write task_packets/judge/<patch_id>.json
        dispatch judge-evolve
        If the judgment.recommendations contains "run_profile":
          dispatch eval-profile(run_profile=true)
          Write a follow-up task_packets/judge/<patch_id>_p.json
          dispatch judge-evolve again
  Budget exhausted → phase = stacking

phase: stacking
  - dispatch judge-evolve (without a patch_id — the agent reads registries and proposes stacks)
  - For each stack spec produced:
      python tools/manage_worktree.py create ... --worktree worktrees/<stack_id>
      python tools/apply_patch_stack.py --stack artifacts/stacks/<stack_id>.json \
        --worktree worktrees/<stack_id> --patches-dir artifacts/patches
      dispatch eval-profile for the stack (run_profile configurable)
      dispatch judge-evolve for the stack (records final status)
  → phase = reporting

phase: reporting
  python tools/summarize_results.py --state-dir state --artifacts-dir artifacts
  python tools/generate_report.py --output artifacts/reports/epoch_<n>.html
  python tools/update_stagnation.py --state-dir state
  verdict = python tools/check_stop_conditions.py --state-dir state
  打印 banner: "=== Epoch <n> done | best Δ=X% SNR=Y | stagnation k/K | <continuing|stopping: reason> ==="
  if verdict.should_stop:
      用一段简短文本告知用户终止原因与最终最佳栈,本轮会话结束
  else:
      epoch_id = verdict.next_epoch_id
      phase = "planning"
      原子更新 state/run_state.json
      立即按 planning 状态机分发 plan,不向用户返回最终消息
```

Every phase transition MUST be committed to `state/run_state.json` BEFORE dispatching the next subagent.

## Recovery Protocol

If you start mid-run (e.g., after a restart):
1. `Read state/run_state.json` — determines `phase` and `epoch_id`.
2. `Read state/summary_latest.json`.
3. `Bash: ls task_packets/*/` — for each packet, check whether its declared output path exists.
4. If a packet exists but its output does not, re-dispatch the matching subagent for that packet.
5. Otherwise, resume the state machine from `phase`.

Never rely on the previous session's conversation history.

## Tools Quick Reference

```
python tools/manage_worktree.py create|list|status|remove ...
python tools/apply_patch_stack.py --stack PATH --worktree DIR [--dry-run]
python tools/analyze_perf.py --task PATH
python tools/analyze_scalar.py --source-root DIR --entry-file FILE --output PATH
python tools/evaluate_patch.py --task PATH --config config/eval_config.yaml --logs-dir artifacts/logs
python tools/profile_kernel.py --task PATH --config config/profile_config.yaml --output PATH
python tools/summarize_results.py [--update-registries --judgment PATH]
python tools/generate_report.py --state-dir state --artifacts-dir artifacts --output PATH
python tools/update_stagnation.py --state-dir state
python tools/check_stop_conditions.py --state-dir state
```
