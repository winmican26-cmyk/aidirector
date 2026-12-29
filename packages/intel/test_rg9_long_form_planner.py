from football_pipeline.config import PipelineConfig
from football_pipeline import long_form_planner
from football_pipeline.long_form_planner import (
    LONG_FORM_PHASES,
    build_long_form_plan,
    merge_long_form_catalog,
)


def test_long_form_planner_imports_event_policy_constants():
    assert "goal" in long_form_planner.MANDATORY_EVENT_TYPES
    assert long_form_planner.DIVERSITY_QUOTAS["likely_shot_like_action"] == 6
    assert long_form_planner.EVENT_IMPORTANCE["likely_goal_moment"] == 1.0


def _catalog_item(index: int, **overrides):
    item = {
        "candidate_key": f"cand_{index:03d}",
        "render_plan_id": f"rp_{index:03d}",
        "event_id": f"evt_{index:03d}",
        "event_type": "likely_goal_moment" if index % 3 == 0 else "likely_shot_like_action",
        "source_start_sec": 60.0 * index,
        "source_end_sec": 60.0 * index + 12.0,
        "peak_sec": 60.0 * index + 8.0,
        "base_duration_sec": 12.0,
        "output_duration_sec": 12.0,
        "caption_text": f"BIG MOMENT {index}",
        "render_qc_score": 0.82,
        "render_qc_score_v2": 0.87,
        "export_priority_score": 0.81,
        "packaging_quality_score": 0.84,
        "event_type_score": 0.85,
        "audio_present": True,
        "truth_source": "real",
        "output_file_path": f"clip_{index}.mp4",
        "query_boost": 0.0,
        "camera_cluster": "fallback_stable_crop",
        "caption_cluster": "big moment",
    }
    item.update(overrides)
    return item


def test_merge_long_form_catalog_merges_scores_and_text():
    catalog = merge_long_form_catalog(
        render_plan_result={
            "render_plans": [
                {
                    "render_plan_id": "rp_000",
                    "candidate_key": "cand_000",
                    "event_id": "evt_000",
                    "source_start_sec": 10.0,
                    "source_end_sec": 22.0,
                    "primary_caption_text": "PRESSURE BUILDING",
                    "secondary_caption_text": "WATCH THIS",
                    "export_priority_score": 0.8,
                    "render_style_profile": {"crop_strategy_label": "stable"},
                }
            ]
        },
        render_exec_result={
            "truth_source": "real",
            "execution_results": [
                {
                    "candidate_key": "cand_000",
                    "render_plan_id": "rp_000",
                    "output_file_path": "clip.mp4",
                    "render_execution_status": "render_succeeded",
                    "render_qc_score": 0.8,
                    "render_qc_score_v2": 0.9,
                    "audio_present": True,
                }
            ],
        },
        event_typing_summary={"events": [{"candidate_key": "cand_000", "event_type_label": "likely_goal_moment", "event_type_score": 0.86}]},
        highlight_packaging_summary={"events": [{"candidate_key": "cand_000", "packaging_quality_score": 0.88, "clip_peak_sec": 18.0}]},
    )
    assert len(catalog) == 1
    assert catalog[0]["event_type"] == "likely_goal_moment"
    assert "PRESSURE BUILDING" in catalog[0]["caption_text"]
    assert catalog[0]["query_boost"] == 0.0


def test_merge_long_form_catalog_applies_query_boost():
    catalog = merge_long_form_catalog(
        render_plan_result={"render_plans": [{"render_plan_id": "rp_000", "candidate_key": "cand_000", "source_start_sec": 0.0, "source_end_sec": 12.0}]},
        render_exec_result={"execution_results": [{"candidate_key": "cand_000", "render_plan_id": "rp_000", "output_file_path": "clip.mp4", "render_execution_status": "render_succeeded"}]},
        query_context={"results": [{"candidate_key": "cand_000", "score": 2.0}]},
    )
    assert catalog[0]["query_boost"] > 0.0


def test_build_long_form_plan_creates_all_phases():
    cfg = PipelineConfig()
    plan = build_long_form_plan(
        clip_catalog=[_catalog_item(i) for i in range(1, 9)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    assert [phase["phase_name"] for phase in plan["phases"]] == LONG_FORM_PHASES


def test_build_long_form_plan_requires_minimum_clip_count():
    cfg = PipelineConfig(long_form_min_clips=6)
    plan = build_long_form_plan(
        clip_catalog=[_catalog_item(1), _catalog_item(2)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    assert "insufficient_high_confidence_clips_for_long_form" in plan["blockers"]


def test_build_long_form_plan_filters_weak_clips():
    cfg = PipelineConfig()
    weak = _catalog_item(1, render_qc_score_v2=0.4, export_priority_score=0.2)
    strong = _catalog_item(2)
    plan = build_long_form_plan(
        clip_catalog=[weak, strong, _catalog_item(3), _catalog_item(4), _catalog_item(5), _catalog_item(6), _catalog_item(7)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    keys = [item["candidate_key"] for item in plan["selected_clips"]]
    assert "cand_001" not in keys


def test_build_long_form_plan_avoids_duplicate_candidate_keys():
    cfg = PipelineConfig()
    duplicate = _catalog_item(1)
    plan = build_long_form_plan(
        clip_catalog=[duplicate, duplicate, _catalog_item(2), _catalog_item(3), _catalog_item(4), _catalog_item(5), _catalog_item(6)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    keys = [item["candidate_key"] for item in plan["selected_clips"]]
    assert len(keys) == len(set(keys))


def test_build_long_form_plan_expands_windows():
    cfg = PipelineConfig()
    plan = build_long_form_plan(
        clip_catalog=[_catalog_item(i) for i in range(1, 9)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    durations = [item["long_form_duration_sec"] for item in plan["selected_clips"]]
    assert max(durations) > 30.0


def test_high_impact_variant_uses_different_expansion_profile():
    cfg = PipelineConfig()
    balanced = build_long_form_plan(
        clip_catalog=[_catalog_item(i) for i in range(1, 9)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    impact = build_long_form_plan(
        clip_catalog=[_catalog_item(i) for i in range(1, 9)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="high_impact",
    )
    assert balanced["total_estimated_duration_sec"] != impact["total_estimated_duration_sec"]


def test_opening_phase_contains_one_or_two_clips():
    cfg = PipelineConfig()
    plan = build_long_form_plan(
        clip_catalog=[_catalog_item(i) for i in range(1, 9)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    opening = next(phase for phase in plan["phases"] if phase["phase_name"] == "opening")
    assert 1 <= len(opening["clips"]) <= 2


def test_closing_phase_prefers_late_match_clips():
    cfg = PipelineConfig()
    clips = [_catalog_item(i, source_start_sec=600.0 * i) for i in range(1, 9)]
    plan = build_long_form_plan(
        clip_catalog=clips,
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    closing = next(phase for phase in plan["phases"] if phase["phase_name"] == "closing_moments")
    assert all(item["source_start_sec"] >= 3600.0 for item in closing["clips"])


def test_plan_contains_honest_limits():
    cfg = PipelineConfig()
    plan = build_long_form_plan(
        clip_catalog=[_catalog_item(i) for i in range(1, 9)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    assert "No true commentary generation" in plan["honest_limits"]


def test_plan_selected_clips_include_phase_labels():
    cfg = PipelineConfig()
    plan = build_long_form_plan(
        clip_catalog=[_catalog_item(i) for i in range(1, 9)],
        match_duration_sec=5400.0,
        config=cfg,
        variant_name="narrative_balanced",
    )
    assert all(item.get("phase") in LONG_FORM_PHASES for item in plan["selected_clips"])
