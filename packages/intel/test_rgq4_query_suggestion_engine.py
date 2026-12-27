import pytest
from football_pipeline.clip_query_engine import parse_clip_query, _generate_suggestion_chips

def test_suggestions_base_essentials():
    parsed = parse_clip_query("random")
    chips = _generate_suggestion_chips(parsed, [], "short")
    assert "all goals" in chips
    assert "big chances" in chips

def test_suggestions_mode_aware_short():
    parsed = parse_clip_query("test")
    chips = _generate_suggestion_chips(parsed, [], "short")
    assert "keeper saves" in chips
    assert "dribbles" in chips
    assert "10 min recap" not in chips

def test_suggestions_mode_aware_long():
    parsed = parse_clip_query("test")
    chips = _generate_suggestion_chips(parsed, [], "long")
    assert "10 min recap" in chips
    assert "best attacking moments" in chips

def test_ordinals_in_suggestions_with_multiple_goals():
    docs = [{"goal_sequence_index": 1}, {"goal_sequence_index": 2}]
    parsed = parse_clip_query("test")
    chips = _generate_suggestion_chips(parsed, docs, "short")
    assert "2nd goal + 10s pre + 20s post" in chips

def test_no_ordinals_without_goals():
    docs = [{"goal_sequence_index": 1}] # Only 1 goal, no 2nd goal
    parsed = parse_clip_query("test")
    chips = _generate_suggestion_chips(parsed, docs, "short")
    assert "2nd goal + 10s pre + 20s post" not in chips

def test_weak_query_promotes_all_goals():
    parsed = parse_clip_query("unsupported garbage")
    chips = _generate_suggestion_chips(parsed, [], "short")
    assert chips[0] == "show me all goals" # Prepended when unsupported

def test_low_confidence_promotes_all_goals():
    parsed = parse_clip_query("all touches") # Low conf
    chips = _generate_suggestion_chips(parsed, [], "short")
    assert chips[0] == "show me all goals"

def test_strong_query_does_not_prepend_all_goals():
    parsed = parse_clip_query("all goals")
    chips = _generate_suggestion_chips(parsed, [], "short")
    assert chips[0] == "all goals"

def test_suggestion_chip_count_limit():
    docs = [{"goal_sequence_index": 1}, {"goal_sequence_index": 2}]
    parsed = parse_clip_query("all touches") # Triggers prepend
    chips = _generate_suggestion_chips(parsed, docs, "long")
    assert len(chips) <= 6

def test_suggestions_contain_big_chances():
    parsed = parse_clip_query("goals")
    chips = _generate_suggestion_chips(parsed, [], "short")
    assert "big chances" in chips
