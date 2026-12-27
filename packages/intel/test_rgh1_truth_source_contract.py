import json
import shutil
import uuid
from pathlib import Path

import pytest

from football_pipeline.io import write_truth_source_summary, write_truth_stage_summary
from football_pipeline.truth_source_contract import (
    EXECUTION_MODES,
    PRODUCT_SAFE_TRUTH_STATES,
    TRUTH_CONFIDENCE_CLASSES,
    TRUTH_RISK_CATEGORIES,
    TRUTH_SOURCE_LABELS,
    annotate_payload,
    build_truth_annotation,
    classify_fallback,
    classify_reconstructed,
    classify_synthetic,
    classify_unknown,
    compute_product_safe_truth_state,
    default_confidence_for_truth_source,
    derive_downstream_truth,
    ensure_execution_mode_truth,
    merge_truth_into_entry,
    strict_real_mode_blocks_annotation,
    validate_execution_mode,
    validate_truth_confidence_class,
    validate_truth_source_label,
)
from football_pipeline.truth_source_summary import (
    build_truth_source_summary,
    build_truth_stage_summary,
    summarize_truth_risk_categories,
)


def test_truth_source_labels_are_exact():
    assert TRUTH_SOURCE_LABELS == ("real", "fallback", "synthetic", "reconstructed", "unknown")


def test_truth_confidence_classes_are_exact():
    assert TRUTH_CONFIDENCE_CLASSES == ("high_truth", "medium_truth", "low_truth", "non_truth_demo_only")


def test_execution_modes_are_exact():
    assert EXECUTION_MODES == ("strict_real_only", "allow_fallback", "debug_synthetic")


def test_product_safe_truth_states_are_exact():
    assert PRODUCT_SAFE_TRUTH_STATES == (
        "fully_real",
        "degraded_but_honest",
        "synthetic_demo_only",
        "reconstructed_partial_state",
        "not_safe_for_claims",
    )


def test_truth_risk_categories_include_required_values():
    assert set(TRUTH_RISK_CATEGORIES) == {
        "hidden_synthetic_risk",
        "silent_fallback_risk",
        "reconstructed_state_risk",
        "strict_real_block_risk",
        "downstream_truth_mismatch_risk",
        "demo_mode_leak_risk",
    }


@pytest.mark.parametrize("label", TRUTH_SOURCE_LABELS)
def test_validate_truth_source_accepts_supported_values(label):
    assert validate_truth_source_label(label) == label


def test_validate_truth_source_rejects_invalid_value():
    with pytest.raises(ValueError):
        validate_truth_source_label("partially_real")


@pytest.mark.parametrize("label", TRUTH_CONFIDENCE_CLASSES)
def test_validate_truth_confidence_accepts_supported_values(label):
    assert validate_truth_confidence_class(label) == label


def test_validate_truth_confidence_rejects_invalid_value():
    with pytest.raises(ValueError):
        validate_truth_confidence_class("truthy")


@pytest.mark.parametrize("mode", EXECUTION_MODES)
def test_validate_execution_mode_accepts_supported_values(mode):
    assert validate_execution_mode(mode) == mode


def test_validate_execution_mode_rejects_invalid_value():
    with pytest.raises(ValueError):
        validate_execution_mode("real_only")


@pytest.mark.parametrize(
    ("truth_source", "expected"),
    [
        ("real", "high_truth"),
        ("fallback", "medium_truth"),
        ("synthetic", "non_truth_demo_only"),
        ("reconstructed", "low_truth"),
        ("unknown", "low_truth"),
    ],
)
def test_default_confidence_for_truth_source_maps_expected_values(truth_source, expected):
    assert default_confidence_for_truth_source(truth_source) == expected


def test_build_truth_annotation_sets_defaults():
    annotation = build_truth_annotation(truth_source="fallback", truth_fallback_reason="crop_failed")
    assert annotation["truth_source"] == "fallback"
    assert annotation["truth_confidence_class"] == "medium_truth"
    assert annotation["truth_fallback_reason"] == "crop_failed"
    assert annotation["strict_real_mode_blocked"] is False


def test_build_truth_annotation_filters_unknown_risks():
    annotation = build_truth_annotation(
        truth_source="synthetic",
        truth_risk_categories=["hidden_synthetic_risk", "made_up_risk"],
    )
    assert annotation["truth_risk_categories"] == ["hidden_synthetic_risk"]


def test_annotate_payload_preserves_existing_fields_and_adds_truth():
    payload = annotate_payload({"job_id": "job_1", "status": "complete"}, truth_source="real")
    assert payload["job_id"] == "job_1"
    assert payload["status"] == "complete"
    assert payload["truth_source"] == "real"


def test_classify_helpers_assign_expected_sources_and_risks():
    assert classify_synthetic("debug_path")["truth_risk_categories"] == ["hidden_synthetic_risk"]
    assert classify_fallback("crop_failed")["truth_risk_categories"] == ["silent_fallback_risk"]
    assert classify_reconstructed("rebuilt_from_files")["truth_risk_categories"] == ["reconstructed_state_risk"]
    assert classify_unknown("missing_artifact")["truth_source"] == "unknown"


def test_derive_downstream_truth_prefers_synthetic_over_real():
    annotation = derive_downstream_truth(
        [build_truth_annotation(truth_source="real"), classify_synthetic("debug_packaged_events")],
        local_truth_source="real",
    )
    assert annotation["truth_source"] == "synthetic"
    assert annotation["truth_fallback_reason"] == "debug_packaged_events"
    assert "downstream_truth_mismatch_risk" in annotation["truth_risk_categories"]


def test_derive_downstream_truth_uses_local_reason_when_supplied():
    annotation = derive_downstream_truth(
        [build_truth_annotation(truth_source="fallback", truth_fallback_reason="upstream_missing")],
        local_truth_source="fallback",
        local_reason="render_execution_used_fallback",
    )
    assert annotation["truth_fallback_reason"] == "render_execution_used_fallback"


def test_derive_downstream_truth_marks_blocked_when_any_upstream_blocked():
    annotation = derive_downstream_truth(
        [build_truth_annotation(truth_source="fallback", strict_real_mode_blocked=True)],
        local_truth_source="fallback",
    )
    assert annotation["strict_real_mode_blocked"] is True
    assert "strict_real_block_risk" in annotation["truth_risk_categories"]


def test_merge_truth_into_entry_applies_derived_annotation():
    merged = merge_truth_into_entry(
        {"candidate_key": "clip_1"},
        build_truth_annotation(truth_source="real"),
        classify_fallback("render_fallback"),
        local_truth_source="real",
    )
    assert merged["candidate_key"] == "clip_1"
    assert merged["truth_source"] == "fallback"
    assert merged["truth_fallback_reason"] == "render_fallback"


def test_strict_real_mode_blocks_annotation_for_synthetic_and_reconstructed_by_default():
    assert strict_real_mode_blocks_annotation(classify_synthetic("demo")) is True
    assert strict_real_mode_blocks_annotation(classify_reconstructed("rebuilt")) is True


def test_strict_real_mode_can_allow_reconstructed_outputs():
    assert strict_real_mode_blocks_annotation(classify_reconstructed("rebuilt"), allow_reconstructed=True) is False


def test_ensure_execution_mode_truth_adds_demo_mode_leak_risk_outside_debug_mode():
    adjusted = ensure_execution_mode_truth(classify_synthetic("debug"), execution_mode="allow_fallback")
    assert "demo_mode_leak_risk" in adjusted["truth_risk_categories"]
    assert adjusted["strict_real_mode_blocked"] is False


def test_compute_product_safe_truth_state_returns_expected_values():
    assert (
        compute_product_safe_truth_state(
            {"upload": build_truth_annotation(truth_source="real")},
            user_visible_synthetic_present=False,
        )
        == "fully_real"
    )
    assert (
        compute_product_safe_truth_state(
            {"render": classify_fallback("crop_failed")},
            user_visible_synthetic_present=False,
        )
        == "degraded_but_honest"
    )
    assert (
        compute_product_safe_truth_state(
            {"render": classify_reconstructed("rebuilt")},
            user_visible_synthetic_present=False,
        )
        == "reconstructed_partial_state"
    )


def test_build_truth_stage_summary_computes_counts_and_flags():
    summary = build_truth_stage_summary(
        {
            "event_generation": build_truth_annotation(truth_source="real"),
            "render_plan": classify_fallback("crop_failed"),
            "render_execution": classify_synthetic("debug_render"),
        },
        execution_mode="allow_fallback",
    )
    assert summary["truth_counts"]["real"] == 1
    assert summary["truth_counts"]["fallback"] == 1
    assert summary["truth_counts"]["synthetic"] == 1
    assert summary["user_visible_synthetic_present"] is True


def test_build_truth_source_summary_includes_job_id_and_limits():
    summary = build_truth_source_summary(
        job_id="job_123",
        execution_mode="allow_fallback",
        stage_annotations={"upload": build_truth_annotation(truth_source="real")},
    )
    assert summary["job_id"] == "job_123"
    assert "honest_limits" in summary
    assert summary["execution_mode"] == "allow_fallback"


def test_summarize_truth_risk_categories_counts_only_known_categories():
    counts = summarize_truth_risk_categories(
        {
            "render_plan": classify_fallback("crop_failed"),
            "render_execution": ensure_execution_mode_truth(classify_synthetic("debug"), execution_mode="allow_fallback"),
        }
    )
    assert counts["silent_fallback_risk"] == 1
    assert counts["hidden_synthetic_risk"] == 1
    assert counts["demo_mode_leak_risk"] == 1


def test_truth_summary_writers_persist_json_payloads():
    temp_dir = Path("workspace") / f"rgh1_test_{uuid.uuid4().hex[:8]}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    source_path = temp_dir / "truth_source_summary.json"
    stage_path = temp_dir / "truth_stage_summary.json"
    payload = build_truth_source_summary(
        job_id="job_write",
        execution_mode="allow_fallback",
        stage_annotations={"upload": build_truth_annotation(truth_source="real")},
    )
    try:
        write_truth_source_summary(source_path, payload)
        write_truth_stage_summary(stage_path, payload["truth_stage_details"])

        assert json.loads(source_path.read_text(encoding="utf-8"))["job_id"] == "job_write"
        assert json.loads(stage_path.read_text(encoding="utf-8"))["upload"]["truth_source"] == "real"
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
