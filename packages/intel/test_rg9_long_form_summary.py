from pathlib import Path

from football_pipeline.long_form_summary import (
    build_long_form_summary,
    write_long_form_summary,
    _variant_quality_score,
    _build_variant_differences,
)


def _make_plan(variant_name, clips=None):
    if clips is None:
        clips = [
            {
                "candidate_key": "cand_001",
                "event_type": "likely_goal_moment",
                "truth_source": "real",
                "render_qc_score_v2": 0.87,
            },
            {
                "candidate_key": "cand_002",
                "event_type": "likely_shot_like_action",
                "truth_source": "real",
                "render_qc_score_v2": 0.82,
            },
        ]
    return {
        "variant_name": variant_name,
        "selected_clips": clips,
        "phases": [
            {
                "phase_name": "opening",
                "clips": [clips[0]] if clips else [],
                "estimated_duration_sec": 25.0,
            },
            {
                "phase_name": "key_events",
                "clips": [clips[1]] if len(clips) > 1 else [],
                "estimated_duration_sec": 30.0,
            },
        ],
    }


def _make_sequence(variant_name, total_duration=300.0):
    return {
        "variant_name": variant_name,
        "segments": [],
        "total_duration_sec": total_duration,
        "blockers": [],
        "warnings": [],
    }


def _make_rendered(variant_name, duration=300.0):
    return {
        "variant_name": variant_name,
        "output_path": f"/output/{variant_name}.mp4",
        "output_filename": f"{variant_name}.mp4",
        "duration_sec": duration,
        "clip_count": 2,
        "audio_present": True,
        "blockers": [],
    }


def test_build_long_form_summary_includes_variants():
    planner = _make_plan("narrative_balanced")
    sequence = _make_sequence("narrative_balanced")
    rendered = _make_rendered("narrative_balanced")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner],
        sequence_outputs=[sequence],
        render_outputs=[rendered],
    )

    assert summary["variant_count"] == 1
    assert len(summary["variants"]) == 1
    assert summary["variants"][0]["variant_name"] == "narrative_balanced"


def test_build_long_form_summary_includes_event_distribution():
    planner = _make_plan("narrative_balanced")
    sequence = _make_sequence("narrative_balanced")
    rendered = _make_rendered("narrative_balanced")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner],
        sequence_outputs=[sequence],
        render_outputs=[rendered],
    )

    assert "likely_goal_moment" in summary["event_distribution"]
    assert "likely_shot_like_action" in summary["event_distribution"]


def test_build_long_form_summary_includes_truth_state():
    planner = _make_plan("narrative_balanced")
    sequence = _make_sequence("narrative_balanced")
    rendered = _make_rendered("narrative_balanced")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner],
        sequence_outputs=[sequence],
        render_outputs=[rendered],
    )

    assert "real" in summary["truth_state_aggregation"]
    assert summary["truth_state_aggregation"]["real"] == 2


def test_build_long_form_summary_includes_phases_breakdown():
    planner = _make_plan("narrative_balanced")
    sequence = _make_sequence("narrative_balanced")
    rendered = _make_rendered("narrative_balanced")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner],
        sequence_outputs=[sequence],
        render_outputs=[rendered],
    )

    phases = summary["variants"][0]["phases_breakdown"]
    assert len(phases) == 2
    assert phases[0]["phase_name"] == "opening"
    assert phases[0]["clip_count"] == 1


def test_build_long_form_summary_handles_two_variants():
    planner1 = _make_plan("narrative_balanced")
    planner2 = _make_plan("high_impact", clips=[
        {"candidate_key": "cand_003", "event_type": "likely_goal_moment", "truth_source": "real", "render_qc_score_v2": 0.9},
        {"candidate_key": "cand_004", "event_type": "penalty", "truth_source": "real", "render_qc_score_v2": 0.88},
    ])
    sequence1 = _make_sequence("narrative_balanced")
    sequence2 = _make_sequence("high_impact")
    rendered1 = _make_rendered("narrative_balanced")
    rendered2 = _make_rendered("high_impact")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner1, planner2],
        sequence_outputs=[sequence1, sequence2],
        render_outputs=[rendered1, rendered2],
    )

    assert summary["variant_count"] == 2
    assert summary["variants"][0]["variant_name"] == "narrative_balanced"
    assert summary["variants"][1]["variant_name"] == "high_impact"


def test_build_long_form_summary_includes_honest_limits():
    planner = _make_plan("narrative_balanced")
    sequence = _make_sequence("narrative_balanced")
    rendered = _make_rendered("narrative_balanced")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner],
        sequence_outputs=[sequence],
        render_outputs=[rendered],
    )

    assert "No true commentary generation" in summary["honest_limits"]


def test_build_long_form_summary_includes_variant_differences():
    planner1 = _make_plan("narrative_balanced")
    planner2 = _make_plan("high_impact", clips=[
        {"candidate_key": "cand_003", "event_type": "likely_goal_moment", "truth_source": "real", "render_qc_score_v2": 0.9},
        {"candidate_key": "cand_001", "event_type": "likely_goal_moment", "truth_source": "real", "render_qc_score_v2": 0.87},
    ])
    sequence1 = _make_sequence("narrative_balanced")
    sequence2 = _make_sequence("high_impact")
    rendered1 = _make_rendered("narrative_balanced")
    rendered2 = _make_rendered("high_impact")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner1, planner2],
        sequence_outputs=[sequence1, sequence2],
        render_outputs=[rendered1, rendered2],
    )

    diffs = summary["variant_differences"]
    assert "selection_overlap_ratio" in diffs
    assert "unique_to_variant_1" in diffs
    assert "unique_to_variant_2" in diffs
    assert "difference_summary" in diffs


def test_write_long_form_summary_writes_file(tmp_path):
    planner = _make_plan("narrative_balanced")
    sequence = _make_sequence("narrative_balanced")
    rendered = _make_rendered("narrative_balanced")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner],
        sequence_outputs=[sequence],
        render_outputs=[rendered],
    )

    output_path = tmp_path / "long_form_summary.json"
    write_long_form_summary(output_path, summary)

    assert output_path.exists()
    import json
    data = json.loads(output_path.read_text())
    assert data["variant_count"] == 1


def test_variant_quality_score_returns_high_for_good_clips():
    selected = [
        {"render_qc_score_v2": 0.9},
        {"render_qc_score_v2": 0.85},
        {"render_qc_score_v2": 0.88},
    ]
    rendered = {"duration_sec": 480.0, "blockers": []}
    sequence = {"total_duration_sec": 480.0, "warnings": []}

    score = _variant_quality_score(selected, rendered, sequence)
    assert score > 0.7


def test_variant_quality_score_penalizes_blockers():
    selected = [
        {"render_qc_score_v2": 0.9},
    ]
    rendered = {"duration_sec": 480.0, "blockers": ["some_blocker"]}
    sequence = {"total_duration_sec": 480.0, "warnings": []}

    score_with_blockers = _variant_quality_score(selected, rendered, sequence)

    rendered_no_blockers = {"duration_sec": 480.0, "blockers": []}
    score_without_blockers = _variant_quality_score(selected, rendered_no_blockers, sequence)

    assert score_with_blockers < score_without_blockers


def test_variant_quality_score_penalizes_warnings():
    selected = [
        {"render_qc_score_v2": 0.9},
    ]
    rendered = {"duration_sec": 480.0, "blockers": []}
    sequence_with_warnings = {"total_duration_sec": 480.0, "warnings": ["warning1", "warning2", "warning3"]}
    sequence_no_warnings = {"total_duration_sec": 480.0, "warnings": []}

    score_with_warnings = _variant_quality_score(selected, rendered, sequence_with_warnings)
    score_no_warnings = _variant_quality_score(selected, rendered, sequence_no_warnings)

    assert score_with_warnings < score_no_warnings


def test_variant_quality_score_penalizes_wrong_duration():
    selected = [
        {"render_qc_score_v2": 0.9},
    ]
    rendered_short = {"duration_sec": 180.0, "blockers": []}
    rendered_good = {"duration_sec": 480.0, "blockers": []}
    sequence = {"total_duration_sec": 480.0, "warnings": []}

    score_short = _variant_quality_score(selected, rendered_short, sequence)
    score_good = _variant_quality_score(selected, rendered_good, sequence)

    assert score_short < score_good


def test_variant_quality_score_zero_for_empty():
    score = _variant_quality_score([], {"duration_sec": 0.0, "blockers": []}, {"total_duration_sec": 0.0, "warnings": []})
    assert score == 0.0


def test_build_variant_differences_returns_default_for_single_variant():
    planner = _make_plan("narrative_balanced")
    diffs = _build_variant_differences([planner])

    assert diffs["selection_overlap_ratio"] == 1.0
    assert diffs["difference_summary"] == "Only one long-form variant was generated."


def test_build_variant_differences_calculates_overlap_for_two_variants():
    planner1 = _make_plan("narrative_balanced")
    planner2 = _make_plan("high_impact", clips=[
        {"candidate_key": "cand_001", "event_type": "likely_goal_moment", "truth_source": "real", "render_qc_score_v2": 0.9},
        {"candidate_key": "cand_003", "event_type": "penalty", "truth_source": "real", "render_qc_score_v2": 0.88},
    ])

    diffs = _build_variant_differences([planner1, planner2])

    assert 0.0 < diffs["selection_overlap_ratio"] <= 1.0
    assert "cand_002" in diffs["unique_to_variant_1"]
    assert "cand_003" in diffs["unique_to_variant_2"]


def test_build_variant_differences_handles_completely_different_clips():
    planner1 = _make_plan("narrative_balanced", clips=[
        {"candidate_key": "cand_001", "event_type": "goal", "truth_source": "real", "render_qc_score_v2": 0.9},
        {"candidate_key": "cand_002", "event_type": "shot", "truth_source": "real", "render_qc_score_v2": 0.85},
    ])
    planner2 = _make_plan("high_impact", clips=[
        {"candidate_key": "cand_003", "event_type": "goal", "truth_source": "real", "render_qc_score_v2": 0.9},
        {"candidate_key": "cand_004", "event_type": "penalty", "truth_source": "real", "render_qc_score_v2": 0.88},
    ])

    diffs = _build_variant_differences([planner1, planner2])

    assert diffs["selection_overlap_ratio"] == 0.0
    assert len(diffs["unique_to_variant_1"]) == 2
    assert len(diffs["unique_to_variant_2"]) == 2


def test_build_long_form_summary_carries_sequence_warnings():
    planner = _make_plan("narrative_balanced")
    sequence = _make_sequence("narrative_balanced")
    sequence["warnings"] = ["opening_hook_not_strongly_supported"]
    rendered = _make_rendered("narrative_balanced")

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner],
        sequence_outputs=[sequence],
        render_outputs=[rendered],
    )

    assert "opening_hook_not_strongly_supported" in summary["variants"][0]["sequence_warnings"]


def test_build_long_form_summary_carries_render_blockers():
    planner = _make_plan("narrative_balanced")
    sequence = _make_sequence("narrative_balanced")
    rendered = _make_rendered("narrative_balanced")
    rendered["blockers"] = ["long_form_concat_failed"]

    summary = build_long_form_summary(
        source_video_path="/video/source.mp4",
        planner_outputs=[planner],
        sequence_outputs=[sequence],
        render_outputs=[rendered],
    )

    assert "long_form_concat_failed" in summary["variants"][0]["render_blockers"]
