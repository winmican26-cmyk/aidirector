import pytest
from football_pipeline.clip_query_engine import parse_clip_query, run_clip_query

def test_fallback_medium_confidence():
    parsed = parse_clip_query("show defense")
    assert parsed.query_result_quality_tier == "medium"
    assert parsed.generation_enabled is True

def test_fallback_approximate_results_allowed():
    # Danger -> fallback -> shots
    parsed = parse_clip_query("danger")
    assert parsed.fallback_used is True
    assert parsed.query_result_quality_tier == "medium"
    assert parsed.generation_enabled is True

def test_unsupported_is_blocked():
    parsed = parse_clip_query("random string that means nothing")
    assert parsed.query_result_quality_tier == "unsupported"
    assert parsed.generation_enabled is False
    assert "Query confidence too low" in parsed.generation_block_reason

def test_no_generation_on_low_confidence():
    parsed = parse_clip_query("all touches")
    assert parsed.query_result_quality_tier == "low"
    assert parsed.generation_enabled is False

def test_generation_enabled_on_high_confidence():
    parsed = parse_clip_query("all goals")
    assert parsed.query_result_quality_tier == "high"
    assert parsed.generation_enabled is True

def test_run_clip_query_returns_fallback_flag():
    res = run_clip_query("defense", [])
    assert res["summary"]["fallback_used"] is True

def test_run_clip_query_returns_quality_tier():
    res = run_clip_query("empty string that is totally unsupported", [])
    assert res["summary"]["query_result_quality_tier"] == "unsupported"

def test_run_clip_query_returns_generation_eligibility():
    res = run_clip_query("all goals", [])
    assert res["intent"]["generation_enabled"] is True

def test_run_clip_query_disables_generation_unsupported():
    res = run_clip_query("xyz nonsense", [])
    assert res["intent"]["generation_enabled"] is False

def test_run_clip_query_fallback_reason_populated():
    res = run_clip_query("danger", [])
    assert res["summary"]["fallback_reason"] is not None

def test_run_clip_query_suggested_actions_respects_mode():
    res_short = run_clip_query("all goals", [], mode="short")
    for a in res_short["suggested_actions"]:
        assert "long_form" not in a["action_type"]

def test_run_clip_query_suggested_actions_long_mode():
    res_long = run_clip_query("all goals", [], mode="long")
    actions = [a["action_type"] for a in res_long["suggested_actions"]]
    assert "generate_long_form" in actions
