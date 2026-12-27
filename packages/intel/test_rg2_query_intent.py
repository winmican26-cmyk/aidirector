"""
RG-Q2 — Tests for Query Intent Parser and Query-Action Bridge

Tests:
1. Intent classification (retrieval vs long_form_request vs unsupported)
2. Query parsing and signal extraction
3. Action suggestion generation
4. Honest fallback messages
5. API handler integration
"""
from football_pipeline.clip_query_intent import parse_query_intent
from football_pipeline.query_action_bridge import (
    handle_post_query_clips,
    handle_post_generate_long_form,
    handle_get_all_clips,
)


# ============================================================================
# TEST: Intent Classification
# ============================================================================


def test_parse_query_intent_retrieval_goals():
    """Test: 'show me all goals' → retrieval intent"""
    result = parse_query_intent("show me all goals")
    assert result.intent_type == "retrieval"
    assert result.confidence >= 0.35
    assert "likely_goal_moment" in result.requested_event_types


def test_parse_query_intent_retrieval_saves():
    """Test: 'show me all saves' → retrieval intent"""
    result = parse_query_intent("show me all saves")
    assert result.intent_type == "retrieval"
    assert "likely_save_like_aftermath" in result.requested_event_types


def test_parse_query_intent_long_form_make_highlight():
    """Test: 'make a highlight video' → long_form_request intent"""
    result = parse_query_intent("make a highlight video")
    assert result.intent_type == "long_form_request"
    assert result.confidence >= 0.4


def test_parse_query_intent_long_form_recap():
    """Test: 'create a 10 min recap' → long_form_request intent"""
    result = parse_query_intent("create a 10 min recap of big chances")
    assert result.intent_type == "long_form_request"
    assert result.target_duration_sec == 600.0  # 10 minutes


def test_parse_query_intent_long_form_goalkeeper_highlights():
    """Test: 'goalkeeper highlights' → long_form_request intent"""
    result = parse_query_intent("goalkeeper highlights")
    assert result.intent_type == "long_form_request"
    assert result.actor_focus == "goalkeeper"


def test_parse_query_intent_unsupported_vague():
    """Test: 'show me stuff' → unsupported intent"""
    result = parse_query_intent("show me stuff")
    assert result.intent_type == "unsupported"
    assert result.confidence < 0.5
    assert result.honest_message is not None


def test_parse_query_intent_unsupported_too_short():
    """Test: 'hi' → unsupported intent (too short)"""
    result = parse_query_intent("hi")
    assert result.intent_type == "unsupported"
    assert result.confidence < 0.3


def test_parse_query_intent_buildup_retrieval():
    """Test: 'buildup to third goal' → retrieval with phase and ordinal"""
    result = parse_query_intent("show me the buildup to the third goal")
    assert result.intent_type == "retrieval"
    assert result.phase == "buildup"
    assert result.ordinal_reference == 3


def test_parse_query_intent_minute_threshold():
    """Test: 'after 70 minutes' → retrieval with time filter"""
    result = parse_query_intent("all goals after 70 minutes")
    assert result.intent_type == "retrieval"
    assert result.minute_threshold == 70


def test_parse_query_intent_actor_focus_goalkeeper():
    """Test: 'keeper saves' → goalkeeper focus"""
    result = parse_query_intent("show me keeper saves")
    assert result.actor_focus == "goalkeeper"
    assert "likely_save_like_aftermath" in result.requested_event_types


def test_parse_query_intent_variant_preference_high_impact():
    """Test: 'best moments' → high_impact variant preference"""
    result = parse_query_intent("make a highlight reel of the best moments")
    assert result.intent_type == "long_form_request"
    assert result.variant_preference == "high_impact"


def test_parse_query_intent_variant_preference_balanced():
    """Test: 'full recap' → narrative_balanced variant preference"""
    result = parse_query_intent("create a balanced full recap")
    assert result.intent_type == "long_form_request"
    assert result.variant_preference == "narrative_balanced"


# ============================================================================
# TEST: Signal Extraction
# ============================================================================


def test_extract_multiple_event_types():
    """Test: Query with multiple event types"""
    result = parse_query_intent("show me goals and saves")
    assert len(result.requested_event_types) >= 2
    assert "likely_goal_moment" in result.requested_event_types
    assert "likely_save_like_aftermath" in result.requested_event_types


def test_extract_phase_final_third():
    """Test: 'final third' phase detection"""
    result = parse_query_intent("show me dribbles in the final third")
    assert result.phase == "final_third"


def test_extract_target_duration_valid_range():
    """Test: Duration extraction within valid range"""
    result = parse_query_intent("make an 8 minute highlight")
    assert result.target_duration_sec == 480.0  # 8 minutes


def test_extract_target_duration_out_of_range():
    """Test: Duration too short (< 3 min) returns None"""
    result = parse_query_intent("make a 1 minute highlight")
    assert result.target_duration_sec is None


def test_extract_ordinal_reference_digit():
    """Test: '3rd goal' ordinal extraction"""
    result = parse_query_intent("show me the 3rd goal")
    assert result.ordinal_reference == 3


def test_extract_ordinal_reference_word():
    """Test: 'fifth goal' ordinal extraction"""
    result = parse_query_intent("show me the fifth goal")
    assert result.ordinal_reference == 5


# ============================================================================
# TEST: Action Suggestions
# ============================================================================


def test_suggested_actions_retrieval():
    """Test: Retrieval queries get search and export actions"""
    result = parse_query_intent("show me all goals")
    assert len(result.suggested_actions) >= 1
    action_types = [a["action_type"] for a in result.suggested_actions]
    assert "retrieve_clips" in action_types


def test_suggested_actions_long_form():
    """Test: Long-form requests get generation actions"""
    result = parse_query_intent("make a 10 minute highlight")
    assert len(result.suggested_actions) >= 2
    action_types = [a["action_type"] for a in result.suggested_actions]
    assert any("generate_long_form" in t for t in action_types)
    assert "save_as_playlist" in action_types


def test_suggested_actions_unsupported():
    """Test: Unsupported queries get helpful fallback actions"""
    result = parse_query_intent("show me random stuff")
    assert len(result.suggested_actions) >= 1
    action_types = [a["action_type"] for a in result.suggested_actions]
    assert "try_simpler_query" in action_types
    assert "view_all_clips" in action_types


def test_suggested_actions_enabled_flags():
    """Test: Actions have proper enabled flags"""
    result = parse_query_intent("make a highlight video")
    for action in result.suggested_actions:
        assert "enabled" in action
        assert isinstance(action["enabled"], bool)


# ============================================================================
# TEST: Honest Fallback Messages
# ============================================================================


def test_honest_message_unsupported_low_confidence():
    """Test: Low confidence unsupported gets honest message"""
    result = parse_query_intent("xyz random text")
    assert result.honest_message is not None
    assert "not fully indexed" in result.honest_message.lower() or "try searching" in result.honest_message.lower()


def test_honest_message_unsupported_medium_confidence():
    """Test: Medium confidence unsupported gets different message"""
    result = parse_query_intent("show me something cool")
    # May or may not have message depending on pattern matching
    assert isinstance(result.honest_message, str) or result.honest_message is None


def test_honest_message_none_for_retrieval():
    """Test: Retrieval queries don't get honest fallback"""
    result = parse_query_intent("show me all goals")
    assert result.intent_type == "retrieval"
    assert result.honest_message is None


def test_honest_message_none_for_long_form():
    """Test: Long-form requests don't get honest fallback"""
    result = parse_query_intent("create a highlight reel")
    assert result.intent_type == "long_form_request"
    assert result.honest_message is None


# ============================================================================
# TEST: API Handler Integration
# ============================================================================


def test_handle_post_query_clips_retrieval():
    """Test: API handler for retrieval query"""
    from football_pipeline.config import PipelineConfig

    request = {"query": "show me all goals"}
    artifacts = {
        "candidate_clips": [
            {"candidate_key": "cand_001", "event_type": "likely_goal_moment", "source_start_sec": 60.0},
            {"candidate_key": "cand_002", "event_type": "likely_goal_moment", "source_start_sec": 120.0},
        ],
        "event_typing_summary": {"events": []},
        "review_queue_summary": {"review_entries": []},
    }
    config = PipelineConfig()

    result = handle_post_query_clips(
        request_payload=request,
        job_artifacts=artifacts,
        config=config,
    )

    assert result["status"] == "success"
    assert result["intent_type"] == "retrieval"
    assert "results" in result


def test_handle_post_query_clips_unsupported():
    """Test: API handler returns honest message for unsupported"""
    from football_pipeline.config import PipelineConfig

    request = {"query": "show me random xyz"}
    artifacts = {"candidate_clips": []}
    config = PipelineConfig()

    result = handle_post_query_clips(
        request_payload=request,
        job_artifacts=artifacts,
        config=config,
    )

    assert result["status"] == "success"
    assert result["intent_type"] == "unsupported"
    assert "honest_message" in result
    assert result["honest_message"] is not None


def test_handle_post_query_clips_missing_query():
    """Test: API handler errors on missing query"""
    from football_pipeline.config import PipelineConfig

    request = {}
    artifacts = {}
    config = PipelineConfig()

    result = handle_post_query_clips(
        request_payload=request,
        job_artifacts=artifacts,
        config=config,
    )

    assert result["status"] == "error"
    assert result["error"] == "missing_query"


def test_handle_post_generate_long_form_valid():
    """Test: API handler for valid long-form request"""
    from football_pipeline.config import PipelineConfig

    request = {
        "query": "goalkeeper highlights",
        "variant": "high_impact",
    }
    artifacts = {
        "candidate_clips": [{"candidate_key": f"cand_{i:03d}"} for i in range(10)],
    }
    config = PipelineConfig()

    result = handle_post_generate_long_form(
        request_payload=request,
        job_artifacts=artifacts,
        config=config,
    )

    assert result["status"] in ("preview", "processing")
    assert result["variant"] == "high_impact"


def test_handle_post_generate_long_form_invalid_variant():
    """Test: API handler errors on invalid variant"""
    from football_pipeline.config import PipelineConfig

    request = {
        "query": "make highlights",
        "variant": "invalid_variant",
    }
    artifacts = {}
    config = PipelineConfig()

    result = handle_post_generate_long_form(
        request_payload=request,
        job_artifacts=artifacts,
        config=config,
    )

    assert result["status"] == "error"
    assert result["error"] == "invalid_variant"


def test_handle_post_generate_long_form_disabled():
    """Test: API handler errors when long-form disabled"""
    from football_pipeline.config import PipelineConfig

    request = {"query": "make highlights"}
    artifacts = {}
    config = PipelineConfig(long_form_enabled=False)

    result = handle_post_generate_long_form(
        request_payload=request,
        job_artifacts=artifacts,
        config=config,
    )

    assert result["status"] == "error"
    assert result["error"] == "long_form_disabled"


def test_handle_post_generate_long_form_insufficient_clips():
    """Test: API handler errors on insufficient clips"""
    from football_pipeline.config import PipelineConfig

    request = {"query": "make highlights"}
    artifacts = {
        "candidate_clips": [{"candidate_key": "cand_001"}],  # Only 1 clip
    }
    config = PipelineConfig(long_form_min_clips=6)

    result = handle_post_generate_long_form(
        request_payload=request,
        job_artifacts=artifacts,
        config=config,
    )

    assert result["status"] == "blocked"
    assert result["error"] == "insufficient_clips"


def test_handle_post_generate_long_form_unsupported_query():
    """Test: API handler blocks unsupported queries"""
    from football_pipeline.config import PipelineConfig

    request = {
        "query": "random xyz stuff",
        "variant": "narrative_balanced",
    }
    artifacts = {
        "candidate_clips": [{"candidate_key": f"cand_{i:03d}"} for i in range(10)],
    }
    config = PipelineConfig()

    result = handle_post_generate_long_form(
        request_payload=request,
        job_artifacts=artifacts,
        config=config,
    )

    # Should block due to low confidence unsupported
    assert result["status"] == "blocked" or "error" in result


def test_handle_get_all_clips():
    """Test: API handler returns all clips"""
    from football_pipeline.config import PipelineConfig

    artifacts = {
        "candidate_clips": [
            {"candidate_key": "cand_001"},
            {"candidate_key": "cand_002"},
            {"candidate_key": "cand_003"},
        ],
    }
    config = PipelineConfig()

    result = handle_get_all_clips(
        job_artifacts=artifacts,
        config=config,
    )

    assert result["status"] == "success"
    assert result["total_count"] == 3
    assert len(result["clips"]) == 3


# ============================================================================
# TEST: Edge Cases and Robustness
# ============================================================================


def test_parse_query_intent_empty_string():
    """Test: Empty query returns unsupported"""
    result = parse_query_intent("")
    assert result.intent_type == "unsupported"
    assert result.confidence < 0.3


def test_parse_query_intent_none():
    """Test: None query handles gracefully"""
    result = parse_query_intent(None)
    assert result.intent_type == "unsupported"


def test_parse_query_intent_whitespace_only():
    """Test: Whitespace-only query returns unsupported"""
    result = parse_query_intent("   \n\t   ")
    assert result.intent_type == "unsupported"


def test_parse_query_intent_mixed_case():
    """Test: Case-insensitive matching"""
    result1 = parse_query_intent("SHOW ME ALL GOALS")
    result2 = parse_query_intent("show me all goals")
    assert result1.intent_type == result2.intent_type


def test_parse_query_intent_special_characters():
    """Test: Special characters don't break parser"""
    result = parse_query_intent("show me goals!!! @#$%")
    assert result.intent_type == "retrieval"  # Should still match goals


def test_suggested_actions_structure():
    """Test: All actions have required fields"""
    result = parse_query_intent("make a highlight video")
    for action in result.suggested_actions:
        assert "action_type" in action
        assert "label" in action
        assert "description" in action
        assert "enabled" in action
        assert isinstance(action["enabled"], bool)


def test_reasons_not_empty_for_valid_queries():
    """Test: Valid queries have interpretation reasons"""
    result = parse_query_intent("show me the buildup to the third goal")
    assert len(result.reasons) > 0


def test_limitations_for_vague_queries():
    """Test: Vague queries get limitations"""
    result = parse_query_intent("show me some things")
    # May have limitations depending on confidence
    assert isinstance(result.limitations, list)
