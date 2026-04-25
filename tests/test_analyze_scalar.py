import json


def test_analyze_scalar_finds_calc_offset(fixtures_dir):
    from perf_agent.tools.analyze_scalar import analyze_file
    out = analyze_file(fixtures_dir / "sample_repo" / "op_kernel" / "sfa_mla.h")
    assert out.bottleneck_type == "scalar_overhead"
    region_names = [r.name for r in out.regions]
    assert "calc_offset" in region_names
    calc = next(r for r in out.regions if r.name == "calc_offset")
    assert calc.metrics["addr_calc_count"] >= 2
    assert calc.metrics["branch_count"] >= 2
    assert calc.metrics["sync_ctrl_count"] >= 2


def test_precompute_intrinsic_args_action_registered():
    """The new scalar family id must be in the direction plugin."""
    from perf_agent.directions.loader import load_direction
    p = load_direction("scalar")
    assert "precompute_intrinsic_args" in p.allowed_actions
    assert "precompute_intrinsic_args" in p.actions
    spec = p.actions["precompute_intrinsic_args"]
    assert spec.composability in ("low", "medium", "high")
    assert any("aiv_scalar_ratio" in a or "aic_scalar_ratio" in a
               for a in spec.applies_when)


def test_analyze_scalar_detects_intrinsic_scalar_args(tmp_path):
    """A region with an intrinsic call whose arg carries scalar arithmetic
    should emit the `precompute_intrinsic_args` candidate action."""
    from perf_agent.tools.analyze_scalar import analyze_file
    src = tmp_path / "k.h"
    src.write_text(
        "inline void kern(int n) {\n"
        "  for (int i = 0; i < n; ++i) {\n"
        "    DataCopy(dst, src, (i * BLOCK_SIZE) + 4);\n"
        "    Mul(a, b, n / 2);\n"
        "  }\n"
        "}\n"
    )
    out = analyze_file(src)
    region = next(r for r in out.regions if r.name == "kern")
    assert region.metrics["intrin_call_count"] >= 2
    assert region.metrics["scalar_arith_in_call_args"] >= 1
    assert "precompute_intrinsic_args" in region.candidate_actions


def test_analyze_perf_emits_full_diagnosis(fixtures_dir, tmp_path):
    from perf_agent.tools.analyze_perf import run_diagnosis
    task = {
        "task_id": "d1", "type": "diagnose", "enabled_directions": ["scalar"],
        "source_roots": [str(fixtures_dir / "sample_repo")],
        "entry_files": [str(fixtures_dir / "sample_repo" / "op_kernel" / "sfa_mla.h")],
        "benchmark_case": "case1",
        "output_file": str(tmp_path / "diag.json"),
    }
    task_file = tmp_path / "task.json"
    task_file.write_text(json.dumps(task))

    run_diagnosis(task_file=task_file)

    diag = json.loads((tmp_path / "diag.json").read_text())
    assert diag["enabled_directions"] == ["scalar"]
    assert diag["dominant_direction"] == "scalar"
    assert diag["direction_scores"]["scalar"] > 0
    assert diag["direction_scores"]["transfer"] == "not_enabled"
    assert "scalar" in diag["directions"]
    assert "transfer" not in diag["directions"]

    summary_file = tmp_path / "diag_summary.json"
    assert summary_file.is_file()
    summary = json.loads(summary_file.read_text())
    assert "dominant_direction" in summary
