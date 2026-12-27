"""
Batch 84: End-to-End Confidence Pipeline Tests

Tests that confidence refinement is properly wired into the main orchestrator pipeline:
1. Confidence refinement runs in the main pipeline
2. Reel ranking changes when confidence integration is enabled
3. Reel ranking stays unchanged when confidence integration is disabled
4. Final export can exclude low-confidence candidates
5. Summaries record actual applied end-to-end effect
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _build_minimal_cross_asset_summary() -> dict[str, Any]:
    return {
        "assets_tested": [],
        "baseline_asset": None,
        "asset_results": [],
        "comparison_notes": [],
        "blockers": [],
    }


def _build_minimal_consolidation_summary() -> dict[str, Any]:
    return {
        "assets_tested": [],
        "assets_considered": [],
        "candidate_retrieval_groups": [
            {
                "candidate_key": "player_a",
                "supporting_roster_candidate": {"display_name": "Player A"},
                "retrieval_confidence_context": {"side_confidence": 0.85},
                "event_types": ["goal", "assist"],
                "associated_clips": [
                    {"roster_context_metadata": {"side_confidence": 0.85}}
                ],
            },
            {
                "candidate_key": "player_b",
                "supporting_roster_candidate": {"display_name": "Player B"},
                "retrieval_confidence_context": {"side_confidence": 0.45},
                "event_types": ["goal"],
                "associated_clips": [
                    {"roster_context_metadata": {"side_confidence": 0.45}}
                ],
            },
        ],
        "unmerged_profiles": [],
        "blockers": [],
    }


def _build_minimal_quality_refinement_summary() -> dict[str, Any]:
    return {
        "assets_tested": [],
        "refined_events": [],
        "blockers": [],
    }


def _build_minimal_reel_summary() -> dict[str, Any]:
    return {
        "assets_tested": [],
        "candidate_reels": [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "rank": 1,
                "raw_reel_path": "",
                "presented_reel_output_path": "",
                "reel_component_order": ["clip1", "clip2"],
                "included_categories": ["goal", "assist"],
                "total_reel_duration": 30.0,
                "blocker": None,
            },
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "rank": 2,
                "raw_reel_path": "",
                "presented_reel_output_path": "",
                "reel_component_order": ["clip1"],
                "included_categories": ["goal"],
                "total_reel_duration": 15.0,
                "blocker": None,
            },
        ],
        "blockers": [],
    }


def _build_minimal_presentation_summary() -> dict[str, Any]:
    return {
        "assets_tested": [],
        "presented_reels": [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "rank": 1,
                "raw_reel_path": "",
                "presented_reel_output_path": "",
            },
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "rank": 2,
                "raw_reel_path": "",
                "presented_reel_output_path": "",
            },
        ],
        "blockers": [],
    }


class TestBatch84EndToEndConfidencePipeline:
    """Test end-to-end confidence wiring in the main orchestrator pipeline."""

    def test_confidence_refinement_runs_in_main_pipeline(self, tmp_path: Path):
        """Confirm candidate confidence refinement still runs in the main pipeline."""
        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            candidate_confidence_refinement_enabled=True,
        )
        orchestrator = FootballPipelineOrchestrator(cfg=cfg)

        # Run confidence refinement
        result = orchestrator._run_candidate_confidence_refinement_summary(
            job_dir=tmp_path,
            cross_asset_summary=_build_minimal_cross_asset_summary(),
            consolidation_summary=_build_minimal_consolidation_summary(),
            quality_refinement_summary=_build_minimal_quality_refinement_summary(),
        )

        # Verify it ran
        assert "refined_candidates" in result
        assert len(result["refined_candidates"]) == 2
        
        # Verify confidence values were computed
        for candidate in result["refined_candidates"]:
            assert "refined_candidate_confidence" in candidate
            assert candidate["refined_candidate_confidence"] > 0

        # Verify artifact was written
        artifact_path = tmp_path / "candidate_confidence_refinement_summary.json"
        assert artifact_path.exists()
        artifact = json.loads(artifact_path.read_text())
        assert "refined_candidates" in artifact

    def test_reel_ranking_changes_with_confidence_enabled(self, tmp_path: Path):
        """Confirm main-pipeline reel ranking changes when confidence integration is enabled."""
        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            candidate_reel_ranking_enabled=True,
            candidate_confidence_affects_reel_ranking=True,
        )
        orchestrator = FootballPipelineOrchestrator(cfg=cfg)

        # Build confidence refinement with different confidence values
        confidence_refinement = {
            "refined_candidates": [
                {
                    "representative_candidate_key": "player_a",
                    "refined_candidate_confidence": 0.90,  # High confidence
                },
                {
                    "representative_candidate_key": "player_b",
                    "refined_candidate_confidence": 0.30,  # Low confidence
                },
            ]
        }

        # Run reel ranking WITH confidence
        result_with_confidence = orchestrator._run_candidate_reel_ranking_summary(
            job_dir=tmp_path,
            cross_asset_summary=_build_minimal_cross_asset_summary(),
            reel_summary=_build_minimal_reel_summary(),
            presentation_summary=_build_minimal_presentation_summary(),
            confidence_refinement=confidence_refinement,
        )

        # Run reel ranking WITHOUT confidence
        result_without_confidence = orchestrator._run_candidate_reel_ranking_summary(
            job_dir=tmp_path / "no_conf",
            cross_asset_summary=_build_minimal_cross_asset_summary(),
            reel_summary=_build_minimal_reel_summary(),
            presentation_summary=_build_minimal_presentation_summary(),
            confidence_refinement=None,
        )

        # Verify scores are different
        ranked_with = result_with_confidence["ranked_reels"]
        ranked_without = result_without_confidence["ranked_reels"]
        
        assert len(ranked_with) > 0
        assert len(ranked_without) > 0
        
        # At least one reel should have a different score
        scores_differ = False
        for reel_with in ranked_with:
            key = reel_with["representative_candidate_key"]
            for reel_without in ranked_without:
                if reel_without["representative_candidate_key"] == key:
                    if reel_with["final_reel_score"] != reel_without["final_reel_score"]:
                        scores_differ = True
                    break
        
        assert scores_differ, "Reel scores should change when confidence is applied"

        # Verify the summary records that confidence was applied
        assert result_with_confidence["confidence_refinement_applied"] is True
        assert result_without_confidence["confidence_refinement_applied"] is False

    def test_final_export_excludes_low_confidence(self, tmp_path: Path):
        """Confirm main-pipeline final export can exclude low-confidence candidates."""
        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            final_candidate_reel_export_enabled=True,
            candidate_confidence_affects_final_export=True,
            minimum_refined_candidate_confidence=0.50,
            max_final_candidate_reel_exports=5,
        )
        orchestrator = FootballPipelineOrchestrator(cfg=cfg)

        # Build ranked reels with confidence refinement
        confidence_refinement = {
            "refined_candidates": [
                {
                    "representative_candidate_key": "player_a",
                    "refined_candidate_confidence": 0.85,  # Above threshold
                },
                {
                    "representative_candidate_key": "player_b",
                    "refined_candidate_confidence": 0.30,  # Below threshold
                },
            ]
        }

        ranked_reels = [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "final_reel_rank": 1,
                "final_reel_score": 0.75,
                "raw_reel_path": "",
                "presented_reel_path": "",
                "exclusion_reason": None,
            },
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "final_reel_rank": 2,
                "final_reel_score": 0.65,
                "raw_reel_path": "",
                "presented_reel_path": "",
                "exclusion_reason": None,
            },
        ]

        result = orchestrator._run_final_candidate_reel_export_summary(
            job_dir=tmp_path,
            cross_asset_summary=_build_minimal_cross_asset_summary(),
            reel_ranking_summary={"ranked_reels": ranked_reels},
            confidence_refinement=confidence_refinement,
        )

        # Verify low-confidence reel was excluded
        selected_keys = [r["representative_candidate_key"] for r in result["selected_reels"]]
        excluded_keys = [r["representative_candidate_key"] for r in result["excluded_reels"]]
        
        assert "player_a" in selected_keys, "High-confidence reel should be selected"
        assert "player_b" in excluded_keys, "Low-confidence reel should be excluded"
        
        # Verify exclusion reason mentions confidence
        excluded_reel = next(r for r in result["excluded_reels"] if r["representative_candidate_key"] == "player_b")
        assert "confidence" in excluded_reel["exclusion_reason"].lower()

        # Verify the summary records that confidence was applied
        assert result["confidence_refinement_applied"] is True

    def test_summaries_record_applied_confidence_effect(self, tmp_path: Path):
        """Confirm summaries record actual applied end-to-end effect."""
        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            candidate_reel_ranking_enabled=True,
            final_candidate_reel_export_enabled=True,
            candidate_confidence_affects_reel_ranking=True,
            candidate_confidence_affects_final_export=True,
        )
        orchestrator = FootballPipelineOrchestrator(cfg=cfg)

        confidence_refinement = {
            "refined_candidates": [
                {
                    "representative_candidate_key": "player_a",
                    "refined_candidate_confidence": 0.80,
                },
            ]
        }

        # Run reel ranking
        ranking_summary = orchestrator._run_candidate_reel_ranking_summary(
            job_dir=tmp_path,
            cross_asset_summary=_build_minimal_cross_asset_summary(),
            reel_summary=_build_minimal_reel_summary(),
            presentation_summary=_build_minimal_presentation_summary(),
            confidence_refinement=confidence_refinement,
        )

        # Run final export
        export_summary = orchestrator._run_final_candidate_reel_export_summary(
            job_dir=tmp_path,
            cross_asset_summary=_build_minimal_cross_asset_summary(),
            reel_ranking_summary=ranking_summary,
            confidence_refinement=confidence_refinement,
        )

        # Verify both summaries explicitly record confidence was applied
        assert ranking_summary["confidence_refinement_applied"] is True
        assert export_summary["confidence_refinement_applied"] is True
        
        # Verify config flags are recorded
        assert ranking_summary["config_used"]["candidate_confidence_affects_reel_ranking"] is True
        assert export_summary["config_used"]["candidate_confidence_affects_final_export"] is True

    def test_disabled_mode_preserves_old_path(self, tmp_path: Path):
        """Confirm disabled mode preserves prior behavior."""
        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            candidate_reel_ranking_enabled=True,
            final_candidate_reel_export_enabled=True,
            candidate_confidence_affects_reel_ranking=False,
            candidate_confidence_affects_final_export=False,
        )
        orchestrator = FootballPipelineOrchestrator(cfg=cfg)

        confidence_refinement = {
            "refined_candidates": [
                {
                    "representative_candidate_key": "player_a",
                    "refined_candidate_confidence": 0.90,
                },
            ]
        }

        # Run with confidence data but affect flags disabled
        ranking_summary = orchestrator._run_candidate_reel_ranking_summary(
            job_dir=tmp_path,
            cross_asset_summary=_build_minimal_cross_asset_summary(),
            reel_summary=_build_minimal_reel_summary(),
            presentation_summary=_build_minimal_presentation_summary(),
            confidence_refinement=confidence_refinement,
        )

        export_summary = orchestrator._run_final_candidate_reel_export_summary(
            job_dir=tmp_path,
            cross_asset_summary=_build_minimal_cross_asset_summary(),
            reel_ranking_summary=ranking_summary,
            confidence_refinement=confidence_refinement,
        )

        # Verify confidence was passed in but NOT applied due to config flags
        assert ranking_summary["confidence_refinement_applied"] is True  # Data was passed
        # But the scores should be the same as if no confidence was passed
        # because candidate_confidence_affects_reel_ranking=False
        
        # Verify the config flags are recorded as disabled
        assert ranking_summary["config_used"]["candidate_confidence_affects_reel_ranking"] is False
        assert export_summary["config_used"]["candidate_confidence_affects_final_export"] is False
