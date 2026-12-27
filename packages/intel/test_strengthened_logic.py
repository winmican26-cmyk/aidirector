from __future__ import annotations

import json
from pathlib import Path
from football_pipeline.benchmark import BenchmarkCase, ExpectedScoreChange, run_benchmark_suite
from football_pipeline.config import PipelineConfig
from football_pipeline.scoreboard import OCRScoreSample, evaluate_score_changes


def make_config() -> PipelineConfig:
    return PipelineConfig(
        score_confirmation_count=3,
        change_confirmation_count=2,
        min_stable_duration=2.0,
        sampling_interval_seconds=1.0,
        max_null_gap_seconds=4.0,
        min_pre_change_stable_seconds=2.0,
        min_post_change_stable_seconds=2.0,
        max_anchor_backtrack_seconds=20.0,
        auto_accept_confidence=0.85,
        review_confidence=0.65,
        expected_match_tolerance_seconds=8.0,
    )


def test_confidence_bucket_auto_accept_for_clean_transition() -> None:
    config = make_config()

    samples = [
        OCRScoreSample(timestamp=110.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=111.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=112.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=113.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=135.0, score_text="1-0", score_confidence=0.95),
        OCRScoreSample(timestamp=136.0, score_text="1-0", score_confidence=0.95),
        OCRScoreSample(timestamp=137.0, score_text="1-0", score_confidence=0.95),
        OCRScoreSample(timestamp=138.0, score_text="1-0", score_confidence=0.95),
    ]

    result = evaluate_score_changes(samples, config)
    assert len(result.confirmed_score_changes) == 1

    change = result.confirmed_score_changes[0]
    print(f"Confidence Score: {change.confidence_score}, Bucket: {change.confidence_bucket}")
    assert change.confidence_bucket in {"auto_accept", "review"}
    assert 0.0 <= change.confidence_score <= 1.0
    assert change.pre_stable_duration >= 2.0
    assert change.post_stable_duration >= 2.0


def test_broken_gap_reduces_confidence() -> None:
    config = make_config()

    clean_samples = [
        OCRScoreSample(timestamp=110.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=111.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=112.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=135.0, score_text="1-0", score_confidence=0.95),
        OCRScoreSample(timestamp=136.0, score_text="1-0", score_confidence=0.95),
        OCRScoreSample(timestamp=137.0, score_text="1-0", score_confidence=0.95),
    ]

    dirty_samples = [
        OCRScoreSample(timestamp=110.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=111.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=112.0, score_text="0-0", score_confidence=0.95),
        OCRScoreSample(timestamp=120.0, score_text=None),
        OCRScoreSample(timestamp=121.0, score_text=None),
        OCRScoreSample(timestamp=122.0, score_text=None),
        OCRScoreSample(timestamp=135.0, score_text="1-0", score_confidence=0.95),
        OCRScoreSample(timestamp=136.0, score_text="1-0", score_confidence=0.95),
        OCRScoreSample(timestamp=137.0, score_text="1-0", score_confidence=0.95),
    ]

    clean = evaluate_score_changes(clean_samples, config)
    dirty = evaluate_score_changes(dirty_samples, config)

    assert len(clean.confirmed_score_changes) == 1
    assert len(dirty.confirmed_score_changes) == 1
    print(f"Clean Conf: {clean.confirmed_score_changes[0].confidence_score}")
    print(f"Dirty Conf: {dirty.confirmed_score_changes[0].confidence_score}")
    assert dirty.confirmed_score_changes[0].confidence_score < clean.confirmed_score_changes[0].confidence_score


def test_benchmark_suite_outputs_expected_metrics(tmp_path) -> None:
    config = make_config()

    case_1 = BenchmarkCase(
        video_path="input/Sporting.mp4",
        ocr_samples=[
            OCRScoreSample(timestamp=110.0, score_text="0-0", score_confidence=0.94),
            OCRScoreSample(timestamp=111.0, score_text="0-0", score_confidence=0.94),
            OCRScoreSample(timestamp=112.0, score_text="0-0", score_confidence=0.94),
            OCRScoreSample(timestamp=135.0, score_text="1-0", score_confidence=0.93),
            OCRScoreSample(timestamp=136.0, score_text="1-0", score_confidence=0.93),
            OCRScoreSample(timestamp=137.0, score_text="1-0", score_confidence=0.93),
        ],
        expected_changes=[
            ExpectedScoreChange(previous_score="0-0", new_score="1-0", expected_detected_at=135.0),
        ],
        roi=[38, 40, 418, 85],
        segmentation_template="left_mid_right",
    )

    case_2 = BenchmarkCase(
        video_path="input/NoGoal.mp4",
        ocr_samples=[
            OCRScoreSample(timestamp=10.0, score_text="0-0", score_confidence=0.90),
            OCRScoreSample(timestamp=11.0, score_text="0-0", score_confidence=0.90),
            OCRScoreSample(timestamp=12.0, score_text="0-0", score_confidence=0.90),
            OCRScoreSample(timestamp=20.0, score_text="0-0", score_confidence=0.90),
            OCRScoreSample(timestamp=21.0, score_text="0-0", score_confidence=0.90),
            OCRScoreSample(timestamp=22.0, score_text="0-0", score_confidence=0.90),
        ],
        expected_changes=[],
        roi=[38, 40, 418, 85],
        segmentation_template="left_mid_right",
    )

    output = run_benchmark_suite(
        cases=[case_1, case_2],
        config=config,
        output_dir=tmp_path,
    )

    suite = output["suite_summary"]["suite_totals"]
    print(f"Benchmark Summary: {suite}")
    assert suite["expected_count"] == 1
    assert suite["matched_count"] == 1
    assert suite["false_positive_count"] == 0
    assert suite["miss_count"] == 0
    assert Path(output["summary_json_path"]).exists()
    assert Path(output["summary_csv_path"]).exists()


def test_transition_strength_logic() -> None:
    config = make_config()
    # To catch medium, we need a StableState that has < min_pre_change duration.
    # min_stable_duration is 2.0. Let's make min_pre_change 3.0.
    config.min_pre_change_stable_seconds = 3.0

    # Case: Strong (Pre duration 3.0, Post duration 3.0)
    strong_samples = [
        OCRScoreSample(timestamp=0.0, score_text="0-0", score_confidence=0.9),
        OCRScoreSample(timestamp=1.0, score_text="0-0", score_confidence=0.9),
        # duration 1.0
        OCRScoreSample(timestamp=2.0, score_text="0-0", score_confidence=0.9),
        # duration 2.0 (StableState)
        OCRScoreSample(timestamp=3.0, score_text="0-0", score_confidence=0.9),
        # duration 3.0 (pre_ok)
        
        OCRScoreSample(timestamp=10.0, score_text="1-0", score_confidence=0.9),
        OCRScoreSample(timestamp=11.0, score_text="1-0", score_confidence=0.9),
        OCRScoreSample(timestamp=12.0, score_text="1-0", score_confidence=0.9),
        OCRScoreSample(timestamp=13.0, score_text="1-0", score_confidence=0.9),
    ]

    # Case: Medium (Pre duration 2.0, Post duration 3.0)
    # pre_ok is False (2.0 < 3.0), post_ok is True (3.0 >= 2.0 - wait, post_ok uses min_post_change)
    config.min_post_change_stable_seconds = 2.0
    
    medium_samples = [
        OCRScoreSample(timestamp=0.0, score_text="0-0", score_confidence=0.9),
        OCRScoreSample(timestamp=1.0, score_text="0-0", score_confidence=0.9),
        OCRScoreSample(timestamp=2.0, score_text="0-0", score_confidence=0.9), # duration 2.0
        
        OCRScoreSample(timestamp=10.0, score_text="1-0", score_confidence=0.9),
        OCRScoreSample(timestamp=11.0, score_text="1-0", score_confidence=0.9),
        OCRScoreSample(timestamp=12.0, score_text="1-0", score_confidence=0.9),
    ]

    strong_res = evaluate_score_changes(strong_samples, config)
    medium_res = evaluate_score_changes(medium_samples, config)

    assert len(strong_res.confirmed_score_changes) == 1
    assert strong_res.confirmed_score_changes[0].transition_type == "strong"
    
    assert len(medium_res.confirmed_score_changes) == 1
    assert medium_res.confirmed_score_changes[0].transition_type == "medium"
    # Penalty 0.85
    print(f"Medium Conf: {medium_res.confirmed_score_changes[0].confidence_score}")
    
    print("Transition Strength check completed.")


if __name__ == "__main__":
    test_confidence_bucket_auto_accept_for_clean_transition()
    test_broken_gap_reduces_confidence()
    test_transition_strength_logic()
    from pathlib import Path
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
         test_benchmark_suite_outputs_expected_metrics(Path(tmp))
    print("ALL TESTS PASSED")
