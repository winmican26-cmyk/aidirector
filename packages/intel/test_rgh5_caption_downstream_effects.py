import json
import shutil
import uuid
from pathlib import Path

from football_pipeline.caption_generation import build_caption_generation_plan
from football_pipeline.caption_intelligence_summary import build_caption_intelligence_summary
from football_pipeline.caption_variation_engine import upgrade_caption_generation_result
from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_caption_generation_summary, write_caption_intelligence_summary


def _packaged_event(event_type: str, idx: int) -> dict:
    return {
        "event_id": f"ev_{idx}",
        "candidate_key": f"clip_{idx}",
        "event_type_label": event_type,
        "clip_start_sec": 10.0 + idx,
        "clip_end_sec": 16.0 + idx,
        "clip_peak_sec": 13.0 + idx,
        "packaging_quality_score": 0.8,
    }


def test_visible_output_diversity_improves_across_multiple_shot_events():
    cfg = PipelineConfig()
    payload = {"events": [
        {
            "event_id": "e1", "candidate_key": "clip_a", "event_type_label": "likely_shot_like_action",
            "clip_start_sec": 10.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch",
            "primary_caption_text": "BIG MOMENT", "secondary_caption_text": "", "commentary_text": None,
            "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7,
            "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8},
        },
        {
            "event_id": "e2", "candidate_key": "clip_b", "event_type_label": "likely_shot_like_action",
            "clip_start_sec": 20.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch",
            "primary_caption_text": "BIG MOMENT", "secondary_caption_text": "", "commentary_text": None,
            "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7,
            "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8},
        },
    ], "summary": {}}
    upgraded = upgrade_caption_generation_result(payload, config=cfg)
    phrases = {event["primary_caption_text"] for event in upgraded["events"]}
    assert len(phrases) >= 2


def test_dribble_shot_and_scramble_feel_distinct():
    cfg = PipelineConfig()
    upgraded = upgrade_caption_generation_result({
        "events": [
            {"event_id": "s", "candidate_key": "s", "event_type_label": "likely_shot_like_action", "clip_start_sec": 1.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
            {"event_id": "d", "candidate_key": "d", "event_type_label": "likely_dribble_breakthrough", "clip_start_sec": 2.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
            {"event_id": "c", "candidate_key": "c", "event_type_label": "likely_scramble_box_action", "clip_start_sec": 3.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
        ], "summary": {}
    }, config=cfg)
    families = {event["caption_template_family"] for event in upgraded["events"]}
    assert len(families) == 3


def test_big_moment_overuse_reduced():
    cfg = PipelineConfig()
    upgraded = upgrade_caption_generation_result({
        "events": [
            {"event_id": "a", "candidate_key": "a", "event_type_label": "likely_shot_like_action", "clip_start_sec": 1.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "BIG MOMENT", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
            {"event_id": "b", "candidate_key": "b", "event_type_label": "likely_shot_like_action", "clip_start_sec": 2.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "BIG MOMENT", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
            {"event_id": "c", "candidate_key": "c", "event_type_label": "likely_shot_like_action", "clip_start_sec": 3.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "BIG MOMENT", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
        ], "summary": {}
    }, config=cfg)
    assert sum(1 for event in upgraded["events"] if event["primary_caption_text"] == "BIG MOMENT") < 3


def test_truth_safety_preserved_when_downgrading():
    cfg = PipelineConfig()
    upgraded = upgrade_caption_generation_result({
        "events": [{
            "event_id": "a", "candidate_key": "a", "event_type_label": "likely_shot_like_action", "clip_start_sec": 1.0,
            "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "HE SCORES",
            "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7,
            "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8},
        }], "summary": {}
    }, config=cfg)
    assert upgraded["events"][0]["caption_truth_downgrade_applied"] is True


def test_no_regression_to_blank_captions():
    cfg = PipelineConfig()
    plan = build_caption_generation_plan(
        [_packaged_event("likely_dribble_breakthrough", 1)],
        event_typing_summary={"events": [{"event_id": "ev_1", "event_type_label": "likely_dribble_breakthrough"}]},
        highlight_packaging_summary={"events": [_packaged_event("likely_dribble_breakthrough", 1)]},
        smart_crop_framing_summary={"events": [{"event_id": "ev_1", "framing_quality_score": 0.9}]},
        render_composition_summary={"events": [{"event_id": "ev_1", "render_quality_score": 0.9, "composition_strategy_label": "balanced_action_first_composition"}]},
        broadcast_payoff_summary={"events": [{"event_id": "ev_1", "broadcast_payoff_confirmation_score": 0.7}]},
        scoreboard_state_summary={"events": []},
        config=cfg,
    )
    event = plan["events"][0]
    assert any([event["primary_caption_text"], event["secondary_caption_text"], event.get("commentary_text") or ""])


def test_end_to_end_artifact_presence():
    temp_dir = Path("workspace") / f"rgh5_downstream_{uuid.uuid4().hex[:8]}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        cfg = PipelineConfig()
        result = upgrade_caption_generation_result({
            "events": [{
                "event_id": "a", "candidate_key": "a", "event_type_label": "likely_cross_like_delivery", "clip_start_sec": 1.0,
                "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "",
                "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7,
                "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8},
            }], "summary": {}
        }, config=cfg)
        intelligence = build_caption_intelligence_summary(result, config=cfg)
        cg_path = temp_dir / "caption_generation_summary.json"
        ci_path = temp_dir / "caption_intelligence_summary.json"
        write_caption_generation_summary(cg_path, result)
        write_caption_intelligence_summary(ci_path, intelligence)
        assert json.loads(cg_path.read_text(encoding="utf-8"))["events"][0]["caption_template_family"] == "cross_delivery_danger"
        assert json.loads(ci_path.read_text(encoding="utf-8"))["summary"]["total_events"] == 1
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_intelligence_quality_present_in_render_input_plan():
    cfg = PipelineConfig()
    plan = build_caption_generation_plan(
        [_packaged_event("likely_shot_like_action", 2)],
        event_typing_summary={"events": [{"event_id": "ev_2", "event_type_label": "likely_shot_like_action"}]},
        highlight_packaging_summary={"events": [_packaged_event("likely_shot_like_action", 2)]},
        smart_crop_framing_summary={"events": [{"event_id": "ev_2", "framing_quality_score": 0.9}]},
        render_composition_summary={"events": [{"event_id": "ev_2", "render_quality_score": 0.9, "composition_strategy_label": "balanced_action_first_composition"}]},
        broadcast_payoff_summary={"events": [{"event_id": "ev_2", "broadcast_payoff_confirmation_score": 0.8}]},
        scoreboard_state_summary={"events": []},
        config=cfg,
    )
    assert "caption_intelligence_quality_score" in plan["events"][0]


def test_caption_intelligence_summary_tracks_repetition_warning_count():
    cfg = PipelineConfig(caption_repetition_warning_threshold=0.2)
    upgraded = upgrade_caption_generation_result({
        "events": [
            {"event_id": "a", "candidate_key": "a", "event_type_label": "likely_shot_like_action", "clip_start_sec": 1.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
            {"event_id": "b", "candidate_key": "b", "event_type_label": "likely_shot_like_action", "clip_start_sec": 2.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
            {"event_id": "c", "candidate_key": "c", "event_type_label": "likely_shot_like_action", "clip_start_sec": 3.0, "caption_mode_label": "single_hook_caption", "caption_style_label": "reaction_punch", "primary_caption_text": "", "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7, "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8}},
        ], "summary": {}
    }, config=cfg)
    summary = build_caption_intelligence_summary(upgraded, config=cfg)
    assert "caption_repetition_warning_count" in summary["summary"]


def test_clearance_captions_remain_minimal_not_hyped():
    cfg = PipelineConfig()
    upgraded = upgrade_caption_generation_result({
        "events": [{
            "event_id": "x", "candidate_key": "x", "event_type_label": "likely_clearance_or_reset_touch", "clip_start_sec": 5.0,
            "caption_mode_label": "single_hook_caption", "caption_style_label": "minimal_clean", "primary_caption_text": "",
            "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.8, "caption_quality_score": 0.7,
            "caption_timing_plan": {"timing_fit_score": 0.8}, "caption_layout_plan": {"layout_confidence": 0.8},
        }], "summary": {}
    }, config=cfg)
    assert upgraded["events"][0]["caption_template_family"] == "clearance_reset_minimal"


def test_ambiguous_event_stays_generic_without_fake_wording():
    cfg = PipelineConfig()
    upgraded = upgrade_caption_generation_result({
        "events": [{
            "event_id": "u", "candidate_key": "u", "event_type_label": "unresolved_or_ambiguous_action", "clip_start_sec": 5.0,
            "caption_mode_label": "single_hook_caption", "caption_style_label": "minimal_clean", "primary_caption_text": "",
            "secondary_caption_text": "", "commentary_text": None, "caption_truth_safety_score": 0.4, "caption_quality_score": 0.5,
            "caption_timing_plan": {"timing_fit_score": 0.7}, "caption_layout_plan": {"layout_confidence": 0.7},
        }], "summary": {}
    }, config=cfg)
    assert upgraded["events"][0]["primary_caption_text"] in {"BIG MOMENT", "PRESSURE BUILDING", "DANGEROUS PHASE", "TENSION RISING"}


def test_config_validation_accepts_rgh5_defaults():
    cfg = PipelineConfig()
    cfg.validate()


def test_config_validation_rejects_invalid_seed_strategy():
    cfg = PipelineConfig(caption_fallback_seed_strategy="random")
    try:
        cfg.validate()
    except ValueError as exc:
        assert "caption_fallback_seed_strategy" in str(exc)
    else:
        raise AssertionError("Expected invalid caption_fallback_seed_strategy to raise ValueError")
