import json
import shutil
import uuid
from pathlib import Path

from football_pipeline.io import write_truth_source_summary, write_truth_stage_summary
from football_pipeline.truth_source_contract import (
    build_truth_annotation,
    classify_fallback,
    classify_reconstructed,
    classify_synthetic,
    classify_unknown,
    derive_downstream_truth,
)
from football_pipeline.truth_source_summary import build_truth_source_summary, build_truth_stage_summary


def test_job_truth_summary_changes_when_fallback_used():
    summary = build_truth_source_summary(
        job_id="job_fallback",
        execution_mode="allow_fallback",
        stage_annotations={
            "event_generation": build_truth_annotation(truth_source="real"),
            "render_execution": classify_fallback("text_overlay_failed_no_text_render_used"),
        },
    )
    assert summary["truth_stage_summary"]["render_execution"] == "fallback"
    assert summary["product_safe_truth_state"] == "degraded_but_honest"


def test_user_visible_synthetic_present_flag_is_true_for_render_plan():
    summary = build_truth_stage_summary(
        {
            "render_plan": classify_synthetic("debug_render_plan"),
        },
        execution_mode="allow_fallback",
    )
    assert summary["user_visible_synthetic_present"] is True
    assert summary["product_safe_truth_state"] == "synthetic_demo_only"


def test_user_visible_synthetic_present_flag_is_false_for_non_visible_stage_only():
    summary = build_truth_stage_summary(
        {
            "event_generation": classify_synthetic("debug_events"),
        },
        execution_mode="allow_fallback",
    )
    assert summary["user_visible_synthetic_present"] is False
    assert summary["product_safe_truth_state"] == "synthetic_demo_only"


def test_reconstructed_state_drives_reconstructed_partial_state():
    summary = build_truth_stage_summary(
        {
            "distribution": classify_reconstructed("state_rebuilt_from_partial_json"),
        },
        execution_mode="allow_fallback",
    )
    assert summary["product_safe_truth_state"] == "reconstructed_partial_state"


def test_strict_real_block_drives_not_safe_for_claims():
    summary = build_truth_stage_summary(
        {
            "event_generation": build_truth_annotation(
                truth_source="fallback",
                strict_real_mode_blocked=True,
                truth_fallback_reason="no_real_events_detected",
            ),
        },
        execution_mode="strict_real_only",
    )
    assert summary["product_safe_truth_state"] == "not_safe_for_claims"


def test_downstream_truth_mismatch_warning_is_recorded():
    mixed = derive_downstream_truth(
        [build_truth_annotation(truth_source="real"), classify_fallback("static_crop")],
        local_truth_source="real",
    )
    summary = build_truth_stage_summary({"render_execution": mixed}, execution_mode="allow_fallback")
    assert "render_execution_downstream_truth_mismatch" in summary["downstream_truth_mismatch_warnings"]


def test_warning_lines_include_stage_and_reason():
    summary = build_truth_stage_summary(
        {
            "distribution": classify_unknown("distribution_history_not_generated"),
        },
        execution_mode="allow_fallback",
    )
    assert summary["warnings"] == ["distribution:distribution_history_not_generated"]


def test_truth_counts_cover_all_known_sources():
    summary = build_truth_stage_summary(
        {
            "upload": build_truth_annotation(truth_source="real"),
            "render_plan": classify_fallback("crop_failed"),
            "publishing": classify_synthetic("demo_publish"),
            "distribution": classify_reconstructed("rebuilt"),
            "history": classify_unknown("missing"),
        },
        execution_mode="allow_fallback",
    )
    assert summary["truth_counts"] == {
        "real": 1,
        "fallback": 1,
        "synthetic": 1,
        "reconstructed": 1,
        "unknown": 1,
    }


def test_extra_summary_fields_are_preserved():
    summary = build_truth_source_summary(
        job_id="job_extra",
        execution_mode="allow_fallback",
        stage_annotations={"upload": build_truth_annotation(truth_source="real")},
        extra_summary={"safe_for_ui": False, "note": "demo"},
    )
    assert summary["safe_for_ui"] is False
    assert summary["note"] == "demo"


def test_truth_summary_writer_outputs_end_to_end_artifacts():
    payload = build_truth_source_summary(
        job_id="job_artifacts",
        execution_mode="allow_fallback",
        stage_annotations={
            "upload": build_truth_annotation(truth_source="real"),
            "distribution": classify_unknown("distribution_plan_not_generated"),
        },
    )
    temp_dir = Path("workspace") / f"rgh1_test_{uuid.uuid4().hex[:8]}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    source_path = temp_dir / "truth_source_summary.json"
    stage_path = temp_dir / "truth_stage_summary.json"
    try:
        write_truth_source_summary(source_path, payload)
        write_truth_stage_summary(stage_path, payload["truth_stage_details"])

        source_json = json.loads(source_path.read_text(encoding="utf-8"))
        stage_json = json.loads(stage_path.read_text(encoding="utf-8"))
        assert source_json["truth_stage_summary"]["distribution"] == "unknown"
        assert stage_json["distribution"]["truth_fallback_reason"] == "distribution_plan_not_generated"
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_no_fake_wording_in_honest_limits():
    summary = build_truth_source_summary(
        job_id="job_limits",
        execution_mode="allow_fallback",
        stage_annotations={"upload": build_truth_annotation(truth_source="real")},
    )
    assert "magically eliminate" in summary["honest_limits"]
    assert "Fallback paths can still exist" in summary["honest_limits"]


def test_distribution_like_unknown_state_is_degraded_but_honest_not_real():
    summary = build_truth_stage_summary(
        {
            "distribution": classify_unknown("distribution_stage_not_run_in_this_runtime_path"),
        },
        execution_mode="allow_fallback",
    )
    assert summary["product_safe_truth_state"] == "degraded_but_honest"
    assert summary["truth_stage_summary"]["distribution"] == "unknown"
