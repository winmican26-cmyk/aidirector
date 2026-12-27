import pytest
from football_pipeline.clip_query_engine import parse_clip_query, _expand_query, _QUERY_EXPANSION_MAP

def test_fuzzy_expansion_big_chances():
    res = _expand_query("show me big chances")
    assert "likely_goal_moment" in res["terms"]
    assert "likely_shot_like_action" in res["terms"]
    assert res["family"] == "attacking_threat"

def test_fuzzy_expansion_best_attacking_moments():
    res = _expand_query("best attacking moments")
    assert "likely_cross_like_delivery" in res["terms"]
    assert res["family"] == "attacking_threat"

def test_fuzzy_expansion_best_plays():
    res = _expand_query("show me the best plays")
    assert "likely_dribble_breakthrough" in res["terms"]
    assert res["family"] == "high_impact"

def test_fuzzy_expansion_recap():
    res = _expand_query("make a recap")
    assert "long_form_request" in res["terms"]
    assert res["family"] == "summary"

def test_unsupported_graceful_fallback_threat():
    res = _expand_query("show the threat")
    assert not res["terms"]
    assert res["fallback_used"] is False

def test_deterministic_synonyms_attack():
    res = _expand_query("attack")
    assert not res["terms"]  # Handled by fallback_map if fully parsed

def test_parse_query_applies_expansion():
    parsed = parse_clip_query("show me big chances")
    assert "likely_goal_moment" in parsed.requested_event_types
    assert parsed.expansion_family == "attacking_threat"

def test_parse_query_deduplicates_terms():
    parsed = parse_clip_query("goal and big chances")
    assert parsed.requested_event_types.count("likely_goal_moment") == 1

def test_parse_query_confidence_drop_on_expansion():
    parsed = parse_clip_query("big chances")
    assert parsed.expansion_confidence == 0.85

def test_parse_query_fallback_threat():
    parsed = parse_clip_query("threat")
    assert parsed.fallback_used is True
    assert "Mapped threat" in parsed.fallback_reason

def test_parse_query_fallback_defense():
    parsed = parse_clip_query("show defense")
    assert parsed.fallback_used is True
    assert "likely_save_like_aftermath" in parsed.expanded_terms

def test_parse_query_fallback_danger():
    parsed = parse_clip_query("danger moments")
    assert parsed.fallback_used is True

def test_parse_query_fallback_top():
    parsed = parse_clip_query("top moments")
    assert parsed.fallback_used is True
    assert "likely_goal_moment" in parsed.expanded_terms

def test_closest_supported_populated():
    parsed = parse_clip_query("big chances")
    assert "likely_goal_moment" in parsed.closest_supported_concepts

def test_closest_supported_populated_on_fallback():
    parsed = parse_clip_query("threat")
    assert "likely_goal_moment" in parsed.closest_supported_concepts

def test_unsupported_concept_remains_empty():
    parsed = parse_clip_query("referee decisions")
    assert not parsed.expanded_terms
    assert not parsed.fallback_used
    assert parsed.query_result_quality_tier == "unsupported"
