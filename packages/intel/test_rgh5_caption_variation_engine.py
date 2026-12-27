import copy

from football_pipeline.caption_variation_engine import (
    build_caption_intelligence_output,
    upgrade_caption_generation_result,
)
from football_pipeline.config import PipelineConfig


def _event(event_type: str, *, candidate_key: str = "clip_1", start: float = 10.0, primary: str = "", secondary: str = "", mode: str = "single_hook_caption", truth: float = 0.8) -> dict:
    return {
        "event_id": f"ev_{candidate_key}_{int(start * 10)}",
        "candidate_key": candidate_key,
        "event_type_label": event_type,
        "clip_start_sec": start,
        "clip_end_sec": start + 6.0,
        "clip_peak_sec": start + 3.0,
        "caption_mode_label": mode,
        "caption_style_label": "reaction_punch",
        "primary_caption_text": primary,
        "secondary_caption_text": secondary,
        "commentary_text": None,
        "caption_truth_safety_score": truth,
        "caption_quality_score": 0.7,
        "caption_timing_plan": {"timing_fit_score": 0.8},
        "caption_layout_plan": {"layout_confidence": 0.8},
        "caption_text_fallback_applied": False,
        "text_suppression_reason": None,
    }


def test_different_event_types_get_distinct_caption_families():
    cfg = PipelineConfig()
    shot = build_caption_intelligence_output(_event("likely_shot_like_action"), caption_generation_summary={"_caption_total_events": 2}, config=cfg)
    dribble = build_caption_intelligence_output(_event("likely_dribble_breakthrough"), caption_generation_summary={"_caption_total_events": 2}, config=cfg)
    assert shot["caption_template_family"] != dribble["caption_template_family"]


def test_shot_family_is_urgent():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(_event("likely_shot_like_action"), caption_generation_summary={"_caption_total_events": 1}, config=cfg)
    assert result["caption_template_family"] == "shot_like_urgent"


def test_dribble_family_is_movement_oriented():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(_event("likely_dribble_breakthrough"), caption_generation_summary={"_caption_total_events": 1}, config=cfg)
    assert result["caption_template_family"] == "dribble_breakthrough_burst"


def test_scramble_family_is_chaotic():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(_event("likely_scramble_box_action"), caption_generation_summary={"_caption_total_events": 1}, config=cfg)
    assert result["caption_template_family"] == "scramble_box_chaos"


def test_same_clip_yields_same_variation_across_reruns():
    cfg = PipelineConfig()
    event = _event("likely_shot_like_action", candidate_key="clip_same", start=14.5)
    one = build_caption_intelligence_output(event, caption_generation_summary={"_caption_total_events": 1}, config=cfg)
    two = build_caption_intelligence_output(event, caption_generation_summary={"_caption_total_events": 1}, config=cfg)
    assert one["primary_caption_text"] == two["primary_caption_text"]
    assert one["caption_variation_index"] == two["caption_variation_index"]


def test_different_clips_vary_phrase_deterministically():
    cfg = PipelineConfig()
    one = build_caption_intelligence_output(_event("likely_shot_like_action", candidate_key="clip_a"), caption_generation_summary={"_caption_total_events": 2}, config=cfg)
    two = build_caption_intelligence_output(_event("likely_shot_like_action", candidate_key="clip_b"), caption_generation_summary={"_caption_total_events": 2}, config=cfg)
    assert (one["primary_caption_text"], one["caption_variation_index"]) != (two["primary_caption_text"], two["caption_variation_index"])


def test_no_empty_caption_when_not_suppressed():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(
        _event("likely_cross_like_delivery", primary="", secondary="", mode="single_hook_caption"),
        caption_generation_summary={"_caption_total_events": 1},
        config=cfg,
    )
    assert result["caption_nonempty_text_guarantee_passed"] is True
    assert result["primary_caption_text"]


def test_suppressed_caption_can_remain_textless():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(
        _event("likely_clearance_or_reset_touch", mode="text_suppressed_for_visual_clarity"),
        caption_generation_summary={"_caption_total_events": 1},
        config=cfg,
    )
    assert result["caption_intelligence_mode"] == "suppressed_minimal"
    assert result["caption_nonempty_text_guarantee_passed"] is True


def test_unsafe_goal_wording_downgrades_to_safe_phrase():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(
        _event("likely_shot_like_action", primary="GOAL", truth=0.8),
        caption_generation_summary={"_caption_total_events": 1},
        config=cfg,
    )
    assert result["caption_truth_downgrade_applied"] is True
    assert result["primary_caption_text"] != "GOAL"


def test_unsafe_he_scores_wording_downgrades_to_safe_phrase():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(
        _event("likely_shot_like_action", primary="HE SCORES", truth=0.8),
        caption_generation_summary={"_caption_total_events": 1},
        config=cfg,
    )
    assert result["caption_truth_downgrade_applied"] is True
    assert "SCORES" not in result["primary_caption_text"].upper()


def test_unsafe_assist_wording_downgrades_for_pass_event():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(
        _event("likely_cutback_or_final_pass", primary="ASSIST", truth=0.8),
        caption_generation_summary={"_caption_total_events": 1},
        config=cfg,
    )
    assert result["caption_truth_downgrade_applied"] is True
    assert result["caption_template_family"] == "cutback_opening_final_ball"


def test_low_truth_score_triggers_downgrade_even_without_keyword():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(
        _event("likely_save_like_aftermath", primary="WHAT A SAVE", truth=0.2),
        caption_generation_summary={"_caption_total_events": 1},
        config=cfg,
    )
    assert result["caption_truth_downgrade_applied"] is True


def test_two_stage_caption_strengthens_when_allowed():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(
        _event("likely_dribble_breakthrough", mode="single_hook_caption"),
        caption_generation_summary={"_caption_total_events": 1},
        config=cfg,
    )
    assert result["caption_mode_label"] == "two_stage_caption"
    assert result["secondary_caption_text"]


def test_two_stage_variation_can_be_disabled():
    cfg = PipelineConfig(caption_two_stage_variation_enabled=False)
    result = build_caption_intelligence_output(
        _event("likely_dribble_breakthrough", mode="single_hook_caption"),
        caption_generation_summary={"_caption_total_events": 1},
        config=cfg,
    )
    assert result["caption_mode_label"] == "single_hook_caption"


def test_repetition_risk_increases_with_family_overuse():
    cfg = PipelineConfig(caption_repetition_warning_threshold=0.2)
    prior = {
        "_caption_total_events": 5,
        "_caption_intelligence_usage_state": {
            "family_counts": {"shot_like_urgent": 3},
            "phrase_counts": {"BIG CHANCE": 3},
            "event_index": 3,
        },
    }
    result = build_caption_intelligence_output(_event("likely_shot_like_action"), caption_generation_summary=prior, config=cfg)
    assert result["caption_repetition_risk"] >= 0.2
    assert result["caption_repetition_warning"] is True


def test_caption_template_family_usage_count_tracks_progressively():
    cfg = PipelineConfig()
    prior = {
        "_caption_total_events": 3,
        "_caption_intelligence_usage_state": {
            "family_counts": {"cross_delivery_danger": 1},
            "phrase_counts": {},
            "event_index": 1,
        },
    }
    result = build_caption_intelligence_output(_event("likely_cross_like_delivery"), caption_generation_summary=prior, config=cfg)
    assert result["caption_template_family_usage_count"] == 2


def test_quality_score_is_bounded():
    cfg = PipelineConfig()
    result = build_caption_intelligence_output(_event("likely_shot_like_action"), caption_generation_summary={"_caption_total_events": 1}, config=cfg)
    assert 0.0 <= result["caption_intelligence_quality_score"] <= 1.0


def test_upgrade_result_preserves_event_count():
    cfg = PipelineConfig()
    result = upgrade_caption_generation_result({"events": [_event("likely_shot_like_action"), _event("likely_dribble_breakthrough")], "summary": {}}, config=cfg)
    assert len(result["events"]) == 2


def test_upgrade_result_populates_summary_counts():
    cfg = PipelineConfig()
    result = upgrade_caption_generation_result({"events": [_event("likely_shot_like_action"), _event("likely_shot_like_action", candidate_key="clip_2")], "summary": {}}, config=cfg)
    assert "caption_family_usage_counts" in result["summary"]
    assert "avg_caption_intelligence_quality_score" in result["summary"]


def test_upgrade_result_is_deterministic_for_same_input():
    cfg = PipelineConfig()
    payload = {"events": [_event("likely_scramble_box_action", candidate_key="clip_x")], "summary": {}}
    one = upgrade_caption_generation_result(copy.deepcopy(payload), config=cfg)
    two = upgrade_caption_generation_result(copy.deepcopy(payload), config=cfg)
    assert one == two
