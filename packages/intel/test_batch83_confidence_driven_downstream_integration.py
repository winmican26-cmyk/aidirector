import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.candidate_reel_ranking import rank_candidate_reels
from football_pipeline.final_candidate_reel_export import select_final_candidate_reel_exports
from football_pipeline.candidate_confidence_refinement import refine_candidate_confidence


def _cfg(**overrides) -> PipelineConfig:
    base = {
        "candidate_reel_ranking_enabled": True,
        "candidate_reel_ranking_weights": None,
        "minimum_candidate_reel_score": 0.10,
        "max_ranked_candidate_reels": 0,
        "prefer_category_diversity_in_candidate_reel_ranking": False,
        "candidate_confidence_refinement_enabled": True,
        "minimum_refined_candidate_confidence": 0.10,
        "candidate_confidence_refinement_weights": None,
        "candidate_confidence_penalty_mode": "additive",
        "candidate_confidence_affects_reel_ranking": True,
        "candidate_confidence_affects_final_export": True,
        "final_candidate_reel_export_enabled": True,
        "max_final_candidate_reel_exports": 3,
        "final_candidate_reel_export_dir_name": "final_candidate_reel_exports",
        "final_candidate_reel_include_bundle": True,
        "final_candidate_reel_include_manifest": True,
        "final_candidate_reel_include_index": True,
    }
    base.update(overrides)
    return PipelineConfig(**base)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_reel_ranking_changes_with_confidence_integration_enabled() -> None:
    """Confirm that refined confidence actually changes reel ranking scores."""
    cfg = _cfg(candidate_confidence_affects_reel_ranking=True)

    # Create two presented reels with identical base scores but different confidence.
    presented_reels = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "rank": 1,
            "raw_reel_path": "reel_a.mp4",
            "presented_reel_output_path": "reel_a_presented.mp4",
            "reel_component_order": [{"clip_index": 1}, {"clip_index": 2}, {"clip_index": 3}],
            "included_categories": ["build_up_candidate", "dribble_sequence_candidate"],
            "total_reel_duration": 18.0,
            "opening_card_applied": True,
            "end_card_applied": True,
            "overlay_text_used": "Side A #7 (side_a_7)",
            "blocker": None,
        },
        {
            "representative_candidate_key": "side_b_3",
            "representative_candidate_label": "Side B #3",
            "rank": 2,
            "raw_reel_path": "reel_b.mp4",
            "presented_reel_output_path": "reel_b_presented.mp4",
            "reel_component_order": [{"clip_index": 1}],
            "included_categories": ["build_up_candidate"],
            "total_reel_duration": 8.0,
            "opening_card_applied": False,
            "end_card_applied": False,
            "overlay_text_used": None,
            "blocker": None,
        },
    ]

    # Confidence refinement with high confidence for side_a_7, low for side_b_3.
    confidence_refinement = {
        "refined_candidates": [
            {
                "representative_candidate_key": "side_a_7",
                "refined_candidate_confidence": 0.805,
            },
            {
                "representative_candidate_key": "side_b_3",
                "refined_candidate_confidence": 0.150,
            },
        ],
        "blockers": [],
    }

    # With confidence integration.
    result_with = rank_candidate_reels(presented_reels, config=cfg, confidence_refinement=confidence_refinement)

    # Without confidence integration (disabled flag).
    cfg_disabled = _cfg(candidate_confidence_affects_reel_ranking=False)
    result_without = rank_candidate_reels(presented_reels, config=cfg_disabled, confidence_refinement=confidence_refinement)

    # Verify confidence changed the scores.
    score_with_a = next(r["final_reel_score"] for r in result_with["ranked_reels"] if r["representative_candidate_key"] == "side_a_7")
    score_without_a = next(r["final_reel_score"] for r in result_without["ranked_reels"] if r["representative_candidate_key"] == "side_a_7")

    # With confidence, side_a_7 should have a higher score due to confidence_contribution.
    assert score_with_a != score_without_a, "Confidence integration should change the score"
    assert score_with_a > score_without_a, "High confidence should increase the score"

    # Verify breakdown shows confidence_contribution when enabled.
    breakdown_with_a = next(r["score_breakdown"] for r in result_with["ranked_reels"] if r["representative_candidate_key"] == "side_a_7")
    assert "confidence_contribution" in breakdown_with_a, "Confidence contribution should be in breakdown when enabled"


def test_reel_ranking_unchanged_when_confidence_disabled() -> None:
    """Confirm that ranking stays the same when confidence integration is disabled."""
    cfg = _cfg(candidate_confidence_affects_reel_ranking=False)

    presented_reels = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "rank": 1,
            "raw_reel_path": "reel_a.mp4",
            "presented_reel_output_path": "reel_a_presented.mp4",
            "reel_component_order": [{"clip_index": 1}, {"clip_index": 2}],
            "included_categories": ["build_up_candidate", "dribble_sequence_candidate"],
            "total_reel_duration": 15.0,
            "opening_card_applied": True,
            "end_card_applied": True,
            "overlay_text_used": "Side A #7 (side_a_7)",
            "blocker": None,
        },
    ]

    confidence_refinement = {
        "refined_candidates": [
            {
                "representative_candidate_key": "side_a_7",
                "refined_candidate_confidence": 0.900,
            },
        ],
        "blockers": [],
    }

    result = rank_candidate_reels(presented_reels, config=cfg, confidence_refinement=confidence_refinement)
    breakdown = result["ranked_reels"][0]["score_breakdown"]

    # When disabled, confidence_contribution should NOT be in breakdown.
    assert "confidence_contribution" not in breakdown, "Confidence should not affect breakdown when disabled"


def test_low_confidence_candidate_demoted_in_reel_ranking() -> None:
    """Confirm that low-confidence candidates get lower scores in reel ranking."""
    cfg = _cfg(candidate_confidence_affects_reel_ranking=True)

    presented_reels = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "rank": 1,
            "raw_reel_path": "reel_a.mp4",
            "presented_reel_output_path": "reel_a_presented.mp4",
            "reel_component_order": [{"clip_index": 1}],
            "included_categories": ["build_up_candidate"],
            "total_reel_duration": 10.0,
            "opening_card_applied": True,
            "end_card_applied": True,
            "overlay_text_used": "Side A #7 (side_a_7)",
            "blocker": None,
        },
        {
            "representative_candidate_key": "side_c_9",
            "representative_candidate_label": "Side C #9",
            "rank": 2,
            "raw_reel_path": "reel_c.mp4",
            "presented_reel_output_path": "reel_c_presented.mp4",
            "reel_component_order": [{"clip_index": 1}],
            "included_categories": ["build_up_candidate"],
            "total_reel_duration": 10.0,
            "opening_card_applied": True,
            "end_card_applied": True,
            "overlay_text_used": "Side C #9 (side_c_9)",
            "blocker": None,
        },
    ]

    # Same base signals but different confidence.
    confidence_refinement = {
        "refined_candidates": [
            {"representative_candidate_key": "side_a_7", "refined_candidate_confidence": 0.800},
            {"representative_candidate_key": "side_c_9", "refined_candidate_confidence": 0.100},
        ],
        "blockers": [],
    }

    result = rank_candidate_reels(presented_reels, config=cfg, confidence_refinement=confidence_refinement)

    score_a = next(r["final_reel_score"] for r in result["ranked_reels"] if r["representative_candidate_key"] == "side_a_7")
    score_c = next(r["final_reel_score"] for r in result["ranked_reels"] if r["representative_candidate_key"] == "side_c_9")

    # High confidence should result in higher score.
    assert score_a > score_c, "High-confidence candidate should have higher score than low-confidence candidate"


def test_low_confidence_candidate_excluded_in_final_export() -> None:
    """Confirm that low-confidence candidates can be excluded from final export."""
    cfg = _cfg(
        candidate_confidence_affects_final_export=True,
        minimum_refined_candidate_confidence=0.50,  # High threshold.
        max_final_candidate_reel_exports=3,
    )

    ranked_reels = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "final_reel_rank": 1,
            "final_reel_score": 0.672,
            "raw_reel_path": "reel_a.mp4",
            "presented_reel_path": "reel_a_presented.mp4",
            "exclusion_reason": None,
        },
        {
            "representative_candidate_key": "side_b_3",
            "representative_candidate_label": "Side B #3",
            "final_reel_rank": 2,
            "final_reel_score": 0.400,
            "raw_reel_path": "reel_b.mp4",
            "presented_reel_path": "reel_b_presented.mp4",
            "exclusion_reason": None,
        },
    ]

    confidence_refinement = {
        "refined_candidates": [
            {"representative_candidate_key": "side_a_7", "refined_candidate_confidence": 0.805},
            {"representative_candidate_key": "side_b_3", "refined_candidate_confidence": 0.200},  # Below 0.50 threshold.
        ],
        "blockers": [],
    }

    root = Path("temp_batch83_export_test")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    result = select_final_candidate_reel_exports(
        ranked_reels,
        job_dir=root,
        config=cfg,
        confidence_refinement=confidence_refinement,
    )

    # side_a_7 should be selected.
    selected_keys = [s["representative_candidate_key"] for s in result["selected_reels"]]
    assert "side_a_7" in selected_keys, "High-confidence candidate should be selected"

    # side_b_3 should be excluded due to low confidence.
    excluded_keys = [e["representative_candidate_key"] for e in result["excluded_reels"]]
    assert "side_b_3" in excluded_keys, "Low-confidence candidate should be excluded"

    # Verify the exclusion reason mentions confidence.
    side_b_excluded = next(e for e in result["excluded_reels"] if e["representative_candidate_key"] == "side_b_3")
    assert "confidence" in side_b_excluded.get("exclusion_reason", "").lower(), "Exclusion reason should mention confidence"

    # Verify confidence_applied_effect is recorded.
    assert side_b_excluded.get("confidence_applied_effect") == "excluded_by_confidence"


def test_summaries_record_actual_applied_effect() -> None:
    """Confirm that summaries clearly record actual applied downstream effects."""
    cfg = _cfg(
        candidate_confidence_affects_final_export=True,
        minimum_refined_candidate_confidence=0.50,
        max_final_candidate_reel_exports=3,
    )

    ranked_reels = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "final_reel_rank": 1,
            "final_reel_score": 0.672,
            "raw_reel_path": "reel_a.mp4",
            "presented_reel_path": "reel_a_presented.mp4",
            "exclusion_reason": None,
        },
        {
            "representative_candidate_key": "side_d_1",
            "representative_candidate_label": "Side D #1",
            "final_reel_rank": 2,
            "final_reel_score": 0.300,
            "raw_reel_path": "reel_d.mp4",
            "presented_reel_path": "reel_d_presented.mp4",
            "exclusion_reason": None,
        },
    ]

    confidence_refinement = {
        "refined_candidates": [
            {"representative_candidate_key": "side_a_7", "refined_candidate_confidence": 0.805},
            {"representative_candidate_key": "side_d_1", "refined_candidate_confidence": 0.150},
        ],
        "blockers": [],
    }

    root = Path("temp_batch83_summary_test")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    result = select_final_candidate_reel_exports(
        ranked_reels,
        job_dir=root,
        config=cfg,
        confidence_refinement=confidence_refinement,
    )

    # Check that applied effects are recorded.
    side_a = next(s for s in result["selected_reels"] if s["representative_candidate_key"] == "side_a_7")
    side_d = next(e for e in result["excluded_reels"] if e["representative_candidate_key"] == "side_d_1")

    assert side_a.get("confidence_applied_effect") == "confidence_considered"
    assert side_d.get("confidence_applied_effect") == "excluded_by_confidence"
    assert side_d.get("refined_candidate_confidence") == 0.150


def test_pipeline_preservation_when_confidence_not_available() -> None:
    """Confirm that current pipeline behavior is preserved when confidence data is absent."""
    cfg = _cfg(candidate_confidence_affects_reel_ranking=True)

    presented_reels = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "rank": 1,
            "raw_reel_path": "reel_a.mp4",
            "presented_reel_output_path": "reel_a_presented.mp4",
            "reel_component_order": [{"clip_index": 1}, {"clip_index": 2}],
            "included_categories": ["build_up_candidate", "dribble_sequence_candidate"],
            "total_reel_duration": 15.0,
            "opening_card_applied": True,
            "end_card_applied": True,
            "overlay_text_used": "Side A #7 (side_a_7)",
            "blocker": None,
        },
    ]

    # No confidence refinement provided.
    result = rank_candidate_reels(presented_reels, config=cfg, confidence_refinement=None)

    # Should still produce a valid ranking without confidence_contribution.
    assert len(result["ranked_reels"]) == 1
    breakdown = result["ranked_reels"][0]["score_breakdown"]
    assert "confidence_contribution" not in breakdown, "No confidence contribution when data not available"


if __name__ == "__main__":
    test_reel_ranking_changes_with_confidence_integration_enabled()
    test_reel_ranking_unchanged_when_confidence_disabled()
    test_low_confidence_candidate_demoted_in_reel_ranking()
    test_low_confidence_candidate_excluded_in_final_export()
    test_summaries_record_actual_applied_effect()
    test_pipeline_preservation_when_confidence_not_available()
    print("PASS: test_batch83_confidence_driven_downstream_integration")
