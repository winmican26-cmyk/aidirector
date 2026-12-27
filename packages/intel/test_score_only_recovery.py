from __future__ import annotations

import json
from pathlib import Path
from football_pipeline.config import PipelineConfig
from football_pipeline.scoreboard import (
    OCRScoreSample, 
    evaluate_score_changes,
    build_score_change_report
)


def make_config() -> PipelineConfig:
    return PipelineConfig(
        score_confirmation_count=2,
        change_confirmation_count=2,
        min_stable_duration=1.0,
        sampling_interval_seconds=1.0,
        max_null_gap_seconds=4.0,
        min_pre_change_stable_seconds=1.0,
        min_post_change_stable_seconds=1.0,
        max_anchor_backtrack_seconds=20.0,
        auto_accept_confidence=0.85,
        review_confidence=0.60,
        expected_match_tolerance_seconds=8.0,
    )


def test_score_only_prestate_can_seed_transition() -> None:
    """
    Case: Sporting.mp4 logic.
    0-0 is seen twice but without a clock (score_only).
    1-0 is seen twice with a clock (full).
    Should confirm transition.
    """
    config = make_config()

    samples = [
        # Pre-state (recovered via template_match)
        OCRScoreSample(
            timestamp=110.0, 
            score_text="0-0", 
            clock_text=None, 
            read_type="score_only", 
            parser_confidence=0.82, 
            template_match=True
        ),
        OCRScoreSample(
            timestamp=111.0, 
            score_text="0-0", 
            clock_text=None, 
            read_type="score_only", 
            parser_confidence=0.82, 
            template_match=True
        ),
        # Post-state (perfectly confirmed)
        OCRScoreSample(
            timestamp=135.0, 
            score_text="1-0", 
            clock_text="33:42", 
            read_type="full", 
            parser_confidence=0.98, 
            template_match=True
        ),
        OCRScoreSample(
            timestamp=136.0, 
            score_text="1-0", 
            clock_text="33:43", 
            read_type="full", 
            parser_confidence=0.98, 
            template_match=True
        ),
    ]

    result = evaluate_score_changes(samples, config)

    assert len(result.confirmed_stable_states) == 2
    assert result.confirmed_stable_states[0].score_text == "0-0"
    assert result.confirmed_stable_states[1].score_text == "1-0"
    assert len(result.confirmed_score_changes) == 1

    change = result.confirmed_score_changes[0]
    assert change.previous_score == "0-0"
    assert change.new_score == "1-0"
    # Verify telemetry
    assert change.previous_read_types["score_only"] == 2
    assert change.previous_read_types["full"] == 0
    assert change.new_read_types["full"] == 2
    
    print("test_score_only_prestate_can_seed_transition: PASSED")


def test_clock_only_does_not_create_score_state() -> None:
    config = make_config()

    samples = [
        OCRScoreSample(timestamp=50.0, score_text=None, clock_text="12:10", read_type="clock_only", parser_confidence=0.40, template_match=True),
        OCRScoreSample(timestamp=51.0, score_text=None, clock_text="12:11", read_type="clock_only", parser_confidence=0.40, template_match=True),
    ]

    result = evaluate_score_changes(samples, config)

    assert len(result.confirmed_stable_states) == 0
    assert len(result.confirmed_score_changes) == 0
    print("test_clock_only_does_not_create_score_state: PASSED")


def test_score_only_reads_are_penalized_not_rejected() -> None:
    """
    Verification that purely score-only reads result in lower confidence than full reads.
    """
    config = make_config()

    samples_full = [
        OCRScoreSample(timestamp=10.0, score_text="0-0", clock_text="00:01", read_type="full", parser_confidence=0.98, template_match=True),
        OCRScoreSample(timestamp=11.0, score_text="0-0", clock_text="00:02", read_type="full", parser_confidence=0.98, template_match=True),
        OCRScoreSample(timestamp=20.0, score_text="1-0", clock_text="10:00", read_type="full", parser_confidence=0.98, template_match=True),
        OCRScoreSample(timestamp=21.0, score_text="1-0", clock_text="10:01", read_type="full", parser_confidence=0.98, template_match=True),
    ]
    
    samples_partial = [
        OCRScoreSample(timestamp=10.0, score_text="0-0", read_type="score_only", parser_confidence=0.82, template_match=True),
        OCRScoreSample(timestamp=11.0, score_text="0-0", read_type="score_only", parser_confidence=0.82, template_match=True),
        OCRScoreSample(timestamp=20.0, score_text="1-0", read_type="score_only", parser_confidence=0.82, template_match=True),
        OCRScoreSample(timestamp=21.0, score_text="1-0", read_type="score_only", parser_confidence=0.82, template_match=True),
    ]

    res_full = evaluate_score_changes(samples_full, config)
    res_partial = evaluate_score_changes(samples_partial, config)

    conf_full = res_full.confirmed_score_changes[0].confidence_score
    conf_partial = res_partial.confirmed_score_changes[0].confidence_score
    
    print(f"Confidence (Full): {conf_full}")
    print(f"Confidence (Score-Only): {conf_partial}")
    
    assert conf_partial < conf_full
    assert res_partial.confirmed_score_changes[0].confidence_bucket in {"auto_accept", "review"}
    print("test_score_only_reads_are_penalized_not_rejected: PASSED")


if __name__ == "__main__":
    test_score_only_prestate_can_seed_transition()
    test_clock_only_does_not_create_score_state()
    test_score_only_reads_are_penalized_not_rejected()
    print("\nALL RECOVERY TESTS PASSED")
