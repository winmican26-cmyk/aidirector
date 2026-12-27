import json
import shutil
import uuid
from pathlib import Path

from football_pipeline.caption_intelligence_summary import build_caption_intelligence_summary
from football_pipeline.caption_variation_engine import upgrade_caption_generation_result
from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_caption_intelligence_summary


def _event(event_type: str, key: str, primary: str = "") -> dict:
    return {
        "event_id": f"ev_{key}",
        "candidate_key": key,
        "event_type_label": event_type,
        "clip_start_sec": 10.0,
        "clip_end_sec": 16.0,
        "clip_peak_sec": 13.0,
        "caption_mode_label": "single_hook_caption",
        "caption_style_label": "reaction_punch",
        "primary_caption_text": primary,
        "secondary_caption_text": "",
        "commentary_text": None,
        "caption_truth_safety_score": 0.8,
        "caption_quality_score": 0.7,
        "caption_timing_plan": {"timing_fit_score": 0.8},
        "caption_layout_plan": {"layout_confidence": 0.8},
    }


def _upgraded_summary():
    cfg = PipelineConfig()
    payload = {
        "events": [
            _event("likely_shot_like_action", "a", "GOAL"),
            _event("likely_dribble_breakthrough", "b"),
            _event("likely_shot_like_action", "c"),
        ],
        "summary": {},
        "blockers": [],
    }
    return build_caption_intelligence_summary(upgrade_caption_generation_result(payload, config=cfg), config=cfg)


def test_family_counts_computed():
    summary = _upgraded_summary()
    assert "caption_family_usage_counts" in summary["summary"]
    assert summary["summary"]["caption_family_usage_counts"]["shot_like_urgent"] >= 1


def test_repeated_phrase_counts_computed():
    summary = _upgraded_summary()
    assert "repeated_phrase_counts" in summary["summary"]


def test_fallback_counts_computed():
    summary = _upgraded_summary()
    assert "fallback_count" in summary["summary"]


def test_downgrade_counts_computed():
    summary = _upgraded_summary()
    assert summary["summary"]["truth_downgrade_count"] >= 1


def test_nonempty_guarantee_tracked():
    summary = _upgraded_summary()
    assert "nonempty_guarantee_pass_count" in summary["summary"]
    assert summary["summary"]["nonempty_guarantee_fail_count"] == 0


def test_empty_input_safe():
    summary = build_caption_intelligence_summary({"events": [], "summary": {}, "blockers": []}, config=PipelineConfig())
    assert summary["summary"]["total_events"] == 0


def test_avg_quality_score_computed():
    summary = _upgraded_summary()
    assert 0.0 <= summary["summary"]["avg_caption_intelligence_quality_score"] <= 1.0


def test_avg_repetition_risk_computed():
    summary = _upgraded_summary()
    assert 0.0 <= summary["summary"]["avg_caption_repetition_risk"] <= 1.0


def test_summary_preserves_events():
    summary = _upgraded_summary()
    assert len(summary["events"]) == 3


def test_honest_limits_copy_present():
    summary = _upgraded_summary()
    assert "not semantic commentary generation" in summary["honest_limits"]
    assert "deterministic safe phrase families and controlled variation" in summary["honest_limits"]


def test_truth_fields_pass_through_when_present():
    summary = build_caption_intelligence_summary(
        {"events": [], "summary": {}, "truth_source": "fallback", "truth_confidence_class": "medium_truth"},
        config=PipelineConfig(),
    )
    assert summary["truth_source"] == "fallback"
    assert summary["truth_confidence_class"] == "medium_truth"


def test_config_used_contains_intelligence_settings():
    summary = _upgraded_summary()
    assert "caption_variation_enabled" in summary["config_used"]
    assert "caption_fallback_seed_strategy" in summary["config_used"]


def test_artifact_writing_works():
    temp_dir = Path("workspace") / f"rgh5_summary_{uuid.uuid4().hex[:8]}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    path = temp_dir / "caption_intelligence_summary.json"
    try:
        summary = _upgraded_summary()
        write_caption_intelligence_summary(path, summary)
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert loaded["summary"]["total_events"] == 3
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_blockers_pass_through():
    summary = build_caption_intelligence_summary({"events": [], "summary": {}, "blockers": [{"reason": "none"}]}, config=PipelineConfig())
    assert summary["blockers"] == [{"reason": "none"}]
