import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.truth_source_contract import (
    build_truth_annotation,
    classify_fallback,
    classify_reconstructed,
    classify_synthetic,
    classify_unknown,
    ensure_execution_mode_truth,
)
from football_pipeline.truth_source_summary import build_truth_stage_summary


def test_pipeline_config_accepts_strict_real_only_mode():
    cfg = PipelineConfig(pipeline_execution_mode="strict_real_only")
    cfg.validate()


def test_pipeline_config_accepts_allow_fallback_mode():
    cfg = PipelineConfig(pipeline_execution_mode="allow_fallback")
    cfg.validate()


def test_pipeline_config_accepts_debug_synthetic_mode():
    cfg = PipelineConfig(pipeline_execution_mode="debug_synthetic")
    cfg.validate()


def test_pipeline_config_rejects_invalid_execution_mode():
    cfg = PipelineConfig(pipeline_execution_mode="real_only")
    with pytest.raises(ValueError):
        cfg.validate()


def test_pipeline_config_rejects_strict_mode_when_synthetic_block_disabled():
    cfg = PipelineConfig(
        pipeline_execution_mode="strict_real_only",
        strict_real_blocks_synthetic_generation=False,
    )
    with pytest.raises(ValueError):
        cfg.validate()


def test_pipeline_config_rejects_strict_mode_when_reconstructed_block_disabled():
    cfg = PipelineConfig(
        pipeline_execution_mode="strict_real_only",
        strict_real_blocks_reconstructed_outputs=False,
    )
    with pytest.raises(ValueError):
        cfg.validate()


def test_pipeline_config_rejects_debug_synthetic_when_truth_tracking_disabled():
    cfg = PipelineConfig(
        pipeline_execution_mode="debug_synthetic",
        truth_source_tracking_enabled=False,
    )
    with pytest.raises(ValueError):
        cfg.validate()


def test_strict_real_mode_blocks_synthetic_annotation():
    adjusted = ensure_execution_mode_truth(classify_synthetic("debug_event_list"), execution_mode="strict_real_only")
    assert adjusted["strict_real_mode_blocked"] is True
    assert adjusted["truth_source"] == "synthetic"


def test_strict_real_mode_blocks_fallback_annotation():
    adjusted = ensure_execution_mode_truth(classify_fallback("crop_failed"), execution_mode="strict_real_only")
    assert adjusted["strict_real_mode_blocked"] is True
    assert adjusted["truth_source"] == "fallback"


def test_strict_real_mode_blocks_reconstructed_annotation_by_default():
    adjusted = ensure_execution_mode_truth(classify_reconstructed("rebuilt_from_mp4"), execution_mode="strict_real_only")
    assert adjusted["strict_real_mode_blocked"] is True


def test_strict_real_mode_can_allow_reconstructed_outputs_explicitly():
    adjusted = ensure_execution_mode_truth(
        classify_reconstructed("rebuilt_from_mp4"),
        execution_mode="strict_real_only",
        allow_reconstructed_outputs=True,
    )
    assert adjusted["strict_real_mode_blocked"] is False


def test_strict_real_mode_keeps_real_annotation_unblocked():
    adjusted = ensure_execution_mode_truth(build_truth_annotation(truth_source="real"), execution_mode="strict_real_only")
    assert adjusted["strict_real_mode_blocked"] is False
    assert adjusted["truth_source"] == "real"


def test_allow_fallback_mode_permits_degraded_outputs_with_labeling():
    adjusted = ensure_execution_mode_truth(classify_fallback("static_crop_used"), execution_mode="allow_fallback")
    assert adjusted["strict_real_mode_blocked"] is False
    assert adjusted["truth_source"] == "fallback"
    assert adjusted["truth_fallback_reason"] == "static_crop_used"


def test_debug_synthetic_mode_labels_synthetic_without_blocking():
    adjusted = ensure_execution_mode_truth(classify_synthetic("demo_seeded_queue"), execution_mode="debug_synthetic")
    assert adjusted["truth_source"] == "synthetic"
    assert adjusted["strict_real_mode_blocked"] is False
    assert "demo_mode_leak_risk" not in adjusted["truth_risk_categories"]


def test_non_debug_mode_never_relables_synthetic_as_real():
    adjusted = ensure_execution_mode_truth(classify_synthetic("demo_seeded_queue"), execution_mode="allow_fallback")
    assert adjusted["truth_source"] == "synthetic"
    assert adjusted["truth_confidence_class"] == "non_truth_demo_only"


def test_strict_real_stage_summary_surfaces_blockers_honestly():
    summary = build_truth_stage_summary(
        {
            "event_generation": classify_synthetic("debug_events"),
            "render_plan": build_truth_annotation(truth_source="real"),
        },
        execution_mode="strict_real_only",
    )
    assert "event_generation_strict_real_mode_blocked" in summary["blockers"]
    assert summary["truth_stage_details"]["event_generation"]["strict_real_mode_blocked"] is True


def test_allow_fallback_stage_summary_does_not_block_empty_unknown_state():
    summary = build_truth_stage_summary(
        {
            "distribution": classify_unknown("distribution_not_generated"),
        },
        execution_mode="allow_fallback",
    )
    assert summary["blockers"] == []
    assert summary["warnings"] == ["distribution:distribution_not_generated"]
