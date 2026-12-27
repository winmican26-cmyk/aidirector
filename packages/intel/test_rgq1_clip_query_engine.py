from football_pipeline.clip_query_engine import parse_clip_query, run_clip_query


def _clip(candidate_key: str, start_sec: float, *, caption: str, rationale: str) -> dict:
    return {
        "candidate_key": candidate_key,
        "caption_text": caption,
        "final_render_rationale": rationale,
        "render_execution_rationale": rationale,
        "source_start_sec": start_sec,
        "source_end_sec": start_sec + 12.0,
        "export_priority_score": 0.8,
        "render_qc_score_v2": 0.85,
        "event_type": "unresolved_or_ambiguous_action",
    }


def test_parse_goalkeeper_touch_query_marks_limitations():
    parsed = parse_clip_query("all touches by the goalkeeper after 70 minutes")
    assert parsed.actor_focus == "goalkeeper"
    assert parsed.minute_threshold == 70
    assert parsed.confidence == "low"
    assert any("Touch-level events" in limitation for limitation in parsed.limitations)


def test_buildup_query_returns_preceding_goal_context():
    clips = [
        _clip("cand_000", 60.0, caption="PRESSURE BUILDING", rationale="Event evt_000 (likely_goal_moment)"),
        _clip("cand_001", 90.0, caption="DANGEROUS PHASE", rationale="Event evt_001 (likely_goal_moment)"),
        _clip("cand_002", 120.0, caption="TENSION RISING", rationale="Event evt_002 (likely_goal_moment)"),
        _clip("cand_003", 150.0, caption="BIG MOMENT", rationale="Event evt_003 (likely_goal_moment)"),
    ]
    response = run_clip_query("show me the buildup to the third goal", clips, {}, {})
    keys = [item["candidate_key"] for item in response["results"]]
    assert response["intent"]["phase"] == "buildup"
    assert response["intent"]["ordinal_reference"] == 3
    assert "cand_002" in keys
    assert "cand_001" in keys


def test_save_query_returns_honest_empty_message_when_index_lacks_saves():
    clips = [
        _clip("cand_000", 60.0, caption="PRESSURE BUILDING", rationale="Event evt_000 (likely_goal_moment)"),
        _clip("cand_001", 90.0, caption="DANGEROUS PHASE", rationale="Event evt_001 (likely_goal_moment)"),
    ]
    response = run_clip_query("all best saves", clips, {}, {})
    assert response["summary"]["overall_confidence"] == "low"
    assert response["results"] == []
    assert "No strong indexed clips matched this request" in response["summary"]["message"]


def test_unsupported_query_returns_no_results_instead_of_generic_ranked_feed():
    clips = [
        _clip("cand_000", 60.0, caption="GOAL", rationale="Event evt_000 (likely_goal_moment)"),
        _clip("cand_001", 90.0, caption="SAVE", rationale="Event evt_001 (likely_save_like_aftermath)"),
    ]
    response = run_clip_query("bookings", clips, {}, {})
    assert response["summary"]["query_result_quality_tier"] == "unsupported"
    assert response["results"] == []
    assert "did not map cleanly" in " ".join(response["intent"]["limitations"])


def test_ordinal_goal_query_is_marked_as_best_effort_not_exact():
    parsed = parse_clip_query("show me the 2nd goal")
    assert parsed.ordinal_reference == 2
    assert parsed.confidence == "medium"
    assert parsed.query_result_quality_tier == "medium"
    assert any("Goal order is inferred" in limitation for limitation in parsed.limitations)
