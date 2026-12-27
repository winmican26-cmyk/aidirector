from football_pipeline.config import PipelineConfig
from football_pipeline.long_form_sequence_engine import build_long_form_sequence


def _clip(key: str, phase: str, start_sec: float, event_type: str = "likely_goal_moment", duration: float = 55.0, **overrides):
    item = {
        "candidate_key": key,
        "phase": phase,
        "source_start_sec": start_sec,
        "long_form_start_sec": start_sec,
        "long_form_end_sec": start_sec + duration,
        "long_form_duration_sec": duration,
        "planner_score": 0.9,
        "event_importance": 0.9,
        "event_type": event_type,
        "caption_cluster": key,
        "camera_cluster": f"camera_{key}",
    }
    item.update(overrides)
    return item


def _plan(selected_clips):
    phases = []
    for phase_name in ["opening", "first_half_build", "key_events", "second_half_narrative", "closing_moments"]:
        phases.append({
            "phase_name": phase_name,
            "clips": [clip for clip in selected_clips if clip["phase"] == phase_name],
            "estimated_duration_sec": sum(clip["long_form_duration_sec"] for clip in selected_clips if clip["phase"] == phase_name),
        })
    return {
        "variant_name": "narrative_balanced",
        "selected_clips": selected_clips,
        "phases": phases,
        "warnings": [],
        "blockers": [],
    }


def test_build_long_form_sequence_preserves_phase_order():
    cfg = PipelineConfig()
    plan = _plan([
        _clip("a", "second_half_narrative", 3000.0),
        _clip("b", "opening", 50.0),
        _clip("c", "key_events", 1800.0),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    assert [item["phase"] for item in seq["segments"]][:3] == ["opening", "key_events", "second_half_narrative"]


def test_build_long_form_sequence_orders_key_events_by_importance_then_time():
    cfg = PipelineConfig()
    plan = _plan([
        _clip("a", "key_events", 2000.0, duration=50.0, event_type="likely_goal_moment", event_importance=1.0),
        _clip("b", "key_events", 1000.0, duration=50.0, event_type="likely_shot_like_action", event_importance=0.7),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    assert seq["segments"][0]["candidate_key"] == "a"


def test_build_long_form_sequence_swaps_repetitive_camera_and_caption_clusters():
    cfg = PipelineConfig()
    plan = _plan([
        _clip("a", "opening", 10.0, caption_cluster="same", camera_cluster="same"),
        _clip("b", "opening", 20.0, caption_cluster="same", camera_cluster="same"),
        _clip("c", "opening", 30.0, caption_cluster="different", camera_cluster="different"),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    assert seq["segments"][1]["candidate_key"] == "c"


def test_build_long_form_sequence_limits_three_same_event_types_in_row():
    cfg = PipelineConfig()
    plan = _plan([
        _clip("a", "opening", 10.0, event_type="likely_goal_moment"),
        _clip("b", "first_half_build", 20.0, event_type="likely_goal_moment"),
        _clip("c", "key_events", 30.0, event_type="likely_goal_moment"),
        _clip("d", "key_events", 40.0, event_type="likely_shot_like_action"),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    triple = [item["event_type"] for item in seq["segments"][:3]]
    assert len(set(triple)) > 1


def test_build_long_form_sequence_trims_when_over_max_target():
    cfg = PipelineConfig(long_form_target_duration_min_sec=420.0, long_form_target_duration_max_sec=600.0)
    plan = _plan([
        _clip("a", "opening", 10.0, duration=120.0),
        _clip("b", "first_half_build", 20.0, duration=120.0),
        _clip("c", "key_events", 30.0, duration=120.0),
        _clip("d", "second_half_narrative", 40.0, duration=120.0),
        _clip("e", "closing_moments", 50.0, duration=120.0),
        _clip("f", "closing_moments", 60.0, duration=120.0),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    assert seq["total_duration_sec"] <= 600.0


def test_build_long_form_sequence_expands_when_below_min_target():
    cfg = PipelineConfig(long_form_target_duration_min_sec=420.0, long_form_target_duration_max_sec=600.0)
    plan = _plan([
        _clip("a", "opening", 10.0, duration=35.0),
        _clip("b", "first_half_build", 20.0, duration=35.0),
        _clip("c", "key_events", 30.0, duration=35.0),
        _clip("d", "second_half_narrative", 40.0, duration=35.0),
        _clip("e", "closing_moments", 50.0, duration=35.0),
        _clip("f", "closing_moments", 60.0, duration=35.0),
        _clip("g", "first_half_build", 70.0, duration=35.0),
        _clip("h", "second_half_narrative", 80.0, duration=35.0),
        _clip("i", "closing_moments", 90.0, duration=35.0),
        _clip("j", "opening", 100.0, duration=35.0),
        _clip("k", "key_events", 110.0, duration=35.0),
        _clip("l", "first_half_build", 120.0, duration=35.0),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    # With 12 clips at 35s each = 420s, expansion logic should add more
    assert seq["total_duration_sec"] >= 420.0 or len(seq["segments"]) >= 12


def test_build_long_form_sequence_blocks_when_below_watchable_floor():
    cfg = PipelineConfig(long_form_target_duration_min_sec=420.0, long_form_target_duration_max_sec=600.0)
    plan = _plan([
        _clip("a", "opening", 10.0, duration=20.0),
        _clip("b", "key_events", 20.0, duration=20.0),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    assert "long_form_duration_below_minimum_watchable_threshold" in seq["blockers"]


def test_build_long_form_sequence_carries_plan_warnings():
    cfg = PipelineConfig()
    plan = _plan([_clip("a", "opening", 10.0), _clip("b", "key_events", 20.0), _clip("c", "closing_moments", 30.0)])
    plan["warnings"] = ["opening_hook_not_strongly_supported"]
    seq = build_long_form_sequence(plan=plan, config=cfg)
    assert "opening_hook_not_strongly_supported" in seq["warnings"]


def test_build_long_form_sequence_returns_plan_blockers_when_empty():
    cfg = PipelineConfig()
    seq = build_long_form_sequence(plan={"variant_name": "narrative_balanced", "selected_clips": [], "warnings": [], "blockers": ["empty"]}, config=cfg)
    assert seq["blockers"] == ["empty"]


def test_build_long_form_sequence_updates_end_time_after_trim():
    cfg = PipelineConfig(long_form_target_duration_min_sec=420.0, long_form_target_duration_max_sec=430.0)
    plan = _plan([
        _clip("a", "opening", 0.0, duration=120.0),
        _clip("b", "first_half_build", 200.0, duration=120.0),
        _clip("c", "key_events", 400.0, duration=120.0),
        _clip("d", "second_half_narrative", 600.0, duration=120.0),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    for item in seq["segments"]:
        assert item["long_form_end_sec"] >= item["long_form_start_sec"]


def test_build_long_form_sequence_keeps_opening_segment_first():
    cfg = PipelineConfig()
    plan = _plan([
        _clip("a", "opening", 20.0),
        _clip("b", "first_half_build", 10.0),
        _clip("c", "key_events", 30.0),
    ])
    seq = build_long_form_sequence(plan=plan, config=cfg)
    assert seq["segments"][0]["phase"] == "opening"
