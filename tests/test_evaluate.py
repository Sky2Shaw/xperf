import json

import pytest


@pytest.fixture
def eval_setup(tmp_path, fixtures_dir):
    """Build a minimal task packet + worktree + mock config + baseline."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "dummy.txt").write_text("ok")

    perf_out = tmp_path / "perf.json"
    perf_out.write_text(json.dumps({"p50_us": 130.0}))

    cfg = tmp_path / "eval.yaml"
    cfg.write_text(f"""
compile_cmd: "true"
correctness_cmd: "true"
perf_cmd: "cat {perf_out}"
perf_output_parser: "json"
perf_output_field: "p50_us"
noise_threshold_pct: 5.0
""")

    baseline_eval = tmp_path / "baseline_eval.json"
    baseline_eval.write_text(json.dumps({
        "patch_id": "baseline", "direction": "scalar", "compile": "pass",
        "correctness": {"primary_case": "pass", "guard_cases": {}},
        "performance": {"baseline_us": 138.0, "candidate_us": 138.0,
                        "delta_pct": 0.0, "repeat": 7, "warmup": 3,
                        "metric": "p50_us", "noise_level_pct": 0.0},
        "target_metric": {"name": "scalar_cycles", "static_delta_pct": "not_analyzed",
                          "profile_delta_pct": "not_profiled"},
        "side_effects": {}, "logs": {},
    }))

    out = tmp_path / "result.json"
    logs = tmp_path / "logs"
    logs.mkdir()

    task = {
        "task_id": "eval_p1", "type": "eval_profile",
        "enabled_directions": ["scalar"],
        "patch_id": "p1", "direction": "scalar",
        "worktree": str(worktree), "benchmark_case": "case1",
        "guard_cases": [],
        "run_compile": True, "run_correctness": True, "run_perf": True,
        "run_static_reanalysis": False, "run_profile": False,
        "compare_to": str(baseline_eval),
        "outputs": {"eval_result": str(out)},
    }
    task_file = tmp_path / "task.json"
    task_file.write_text(json.dumps(task))

    return {"task_file": task_file, "config": cfg, "out": out, "logs": logs}


def test_evaluate_happy_path(eval_setup):
    from perf_agent.tools.evaluate import run_evaluation
    run_evaluation(
        task_file=eval_setup["task_file"],
        config_file=eval_setup["config"],
        logs_dir=eval_setup["logs"],
        repeat=3, warmup=1,
    )
    result = json.loads(eval_setup["out"].read_text())
    assert result["compile"] == "pass"
    assert result["correctness"]["primary_case"] == "pass"
    assert result["performance"]["candidate_us"] == 130.0
    assert result["performance"]["baseline_us"] == 138.0
    # 130 vs 138: delta_pct = (130-138)/138*100 ≈ -5.797
    assert result["performance"]["delta_pct"] < -5.0


def test_evaluate_compile_failure_writes_failure_json(tmp_path):
    from perf_agent.tools.evaluate import run_evaluation

    cfg = tmp_path / "eval.yaml"
    cfg.write_text(
        'compile_cmd: "false"\n'
        'correctness_cmd: "true"\n'
        'perf_cmd: "true"\n'
        'perf_output_parser: "json"\n'
        'perf_output_field: "p50_us"\n'
        'noise_threshold_pct: 5.0\n'
    )

    out = tmp_path / "r.json"
    task = {
        "task_id": "t", "type": "eval_profile", "enabled_directions": ["scalar"],
        "patch_id": "px", "direction": "scalar",
        "worktree": str(tmp_path), "benchmark_case": "c",
        "guard_cases": [],
        "run_compile": True, "run_correctness": False, "run_perf": False,
        "run_static_reanalysis": False, "run_profile": False,
        "outputs": {"eval_result": str(out)},
    }
    tf = tmp_path / "task.json"
    tf.write_text(json.dumps(task))

    run_evaluation(task_file=tf, config_file=cfg, logs_dir=tmp_path / "logs")

    result = json.loads(out.read_text())
    assert result["compile"] == "fail"
    failure = out.with_suffix(".failure.json")
    assert failure.is_file()


def test_profile_mock_parser(tmp_path, fixtures_dir):
    from perf_agent.tools.profile import run_profile

    cfg = tmp_path / "profile.yaml"
    cfg.write_text(f"""
profile_cmd: "true"
parser: "mock"
mock_data: "{fixtures_dir / 'mock_profile_data.json'}"
""")

    out = tmp_path / "profile_summary.json"
    task = {
        "task_id": "p_p1", "type": "eval_profile", "enabled_directions": ["scalar"],
        "patch_id": "p1", "direction": "scalar",
        "worktree": str(tmp_path), "benchmark_case": "case1",
        "guard_cases": [],
        "run_compile": False, "run_correctness": False, "run_perf": False,
        "run_static_reanalysis": False, "run_profile": True,
        "profile_mode": "direction_focus", "profile_direction": "scalar",
        "outputs": {"eval_result": str(tmp_path / "eval_unused.json")},
    }
    tf = tmp_path / "task.json"
    tf.write_text(json.dumps(task))

    run_profile(task_file=tf, config_file=cfg, output=out)

    summary = json.loads(out.read_text())
    assert summary["parser_status"] == "ok"
    assert summary["target_metric_diff"]["metric"] == "scalar_cycles"


def test_profile_ascend_stub_returns_not_implemented(tmp_path):
    from perf_agent.tools.profile import run_profile

    cfg = tmp_path / "profile.yaml"
    cfg.write_text('profile_cmd: "true"\nparser: "ascend"\n')

    out = tmp_path / "profile_summary.json"
    task = {
        "task_id": "p_p1", "type": "eval_profile", "enabled_directions": ["scalar"],
        "patch_id": "p1", "direction": "scalar",
        "worktree": str(tmp_path), "benchmark_case": "case1",
        "guard_cases": [],
        "run_compile": False, "run_correctness": False, "run_perf": False,
        "run_static_reanalysis": False, "run_profile": True,
        "outputs": {"eval_result": str(tmp_path / "eval_unused.json")},
    }
    tf = tmp_path / "task.json"
    tf.write_text(json.dumps(task))

    run_profile(task_file=tf, config_file=cfg, output=out)

    summary = json.loads(out.read_text())
    assert summary["parser_status"] == "not_implemented"


def test_cmd_render_quotes_and_filters_vars():
    """Bug 1 guardrail: shared render helper handles the exact variables
    both evaluate_config.yaml and profile_config.yaml reference, shell-quotes
    untrusted values, and silently drops anything not in the allowlist."""
    from perf_agent.tools._cmd_render import render, ALLOWED_TEMPLATE_VARS

    assert ALLOWED_TEMPLATE_VARS == {
        "worktree", "benchmark_case", "repeat", "warmup", "patch_id",
    }
    out = render(
        "MODE=profile bench.sh {worktree} {warmup} {repeat}",
        {"worktree": "/tmp/with space", "warmup": 5, "repeat": 10, "bogus": "x"},
    )
    # worktree is quoted, bogus ignored, ints render bare-quoted (shlex.quote
    # of "5" is "5" because no special chars).
    assert "'/tmp/with space'" in out
    assert "bogus" not in out


def test_profile_json_passthrough_renders_command(tmp_path, fixtures_dir, monkeypatch):
    """End-to-end: profile.run_profile substitutes {worktree} etc. in
    profile_cmd via the shared render helper. We mock subprocess.run so the
    test stays hermetic."""
    from perf_agent.tools import profile as profile_mod
    from subprocess import CompletedProcess

    payload = json.loads((fixtures_dir / "mock_profile_data.json").read_text())
    captured: dict = {}

    def fake_run(cmd, shell, capture_output, text, check):  # noqa: ARG001
        captured["cmd"] = cmd
        return CompletedProcess(args=cmd, returncode=0, stdout=json.dumps(payload), stderr="")

    import subprocess as _sp
    monkeypatch.setattr(_sp, "run", fake_run)

    cfg = tmp_path / "profile.yaml"
    cfg.write_text(
        'profile_cmd: "MODE=profile bench.sh {worktree} {warmup} {repeat}"\n'
        'parser: "json_passthrough"\n'
    )
    out = tmp_path / "profile_summary.json"
    worktree = tmp_path / "wt"
    worktree.mkdir()
    task = {
        "task_id": "p", "type": "eval_profile", "enabled_directions": ["scalar"],
        "patch_id": "p1", "direction": "scalar",
        "worktree": str(worktree), "benchmark_case": "case1",
        "guard_cases": [],
        "run_compile": False, "run_correctness": False, "run_perf": False,
        "run_static_reanalysis": False, "run_profile": True,
        "outputs": {"eval_result": str(tmp_path / "eval.json")},
    }
    tf = tmp_path / "task.json"
    tf.write_text(json.dumps(task))

    profile_mod.run_profile(task_file=tf, config_file=cfg, output=out)

    assert str(worktree) in captured["cmd"]
    assert "{worktree}" not in captured["cmd"]  # substitution happened
    summary = json.loads(out.read_text())
    assert summary["parser_status"] == "ok"
