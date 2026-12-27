"""
Batch 100: Reviewer Pattern Insights Tests

Tests insight generation for:
- high override tendency
- strong machine alignment
- low consistency behavior
- confidence threshold mismatch
- annotation-sensitive pattern
- insufficient volume
- deterministic ordering
- max insights cap
- artifact writing
- disabled mode
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.reviewer_pattern_insights import build_reviewer_pattern_insights


def _make_analytics(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_analytics": entries, "summary_stats": {"total_reviewers": len(entries)}}


def _make_consistency(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_consistency": entries, "summary_stats": {"total_reviewers": len(entries)}}


def _make_annotations(keys: list[str], tags_map: dict[str, list[str]] | None = None) -> dict[str, Any]:
    records = []
    for key in keys:
        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "annotation_tags": (tags_map or {}).get(key, []),
            "annotation_flags": {},
            "annotation_status": "draft",
            "annotated_by_reviewer_id": None,
            "annotation_created_at": "2025-01-01T00:00:00.000000Z",
            "annotation_updated_at": "2025-01-01T00:00:00.000000Z",
        })
    return {"annotation_records": records}


def _make_action_log(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"action_events": events, "summary_stats": {"total_events": len(events)}}


class TestBatch100ReviewerPatternInsights:
    """Test reviewer pattern insight generation."""

    def test_insights_generate(self):
        """Confirm insights are generated from analytics + consistency."""
        cfg = PipelineConfig(reviewer_pattern_insights_enabled=True)
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.10,
            "rejection_rate": 0.10, "confirmation_rate": 0.80,
            "high_confidence_reject_count": 0, "low_confidence_approve_count": 0,
        }])
        consistency = _make_consistency([{
            "reviewer_id": "r1", "consistency_score": 0.85, "consistency_band": "high",
        }])
        annotations = _make_annotations(["a"])
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        assert len(result["reviewer_pattern_insights"]) >= 1

    def test_high_override_tendency_detected(self):
        """Confirm override_rate > threshold triggers high_override_tendency."""
        cfg = PipelineConfig(
            reviewer_pattern_insights_enabled=True,
            reviewer_override_rate_high_threshold=0.35,
        )
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.50,
            "rejection_rate": 0.10, "confirmation_rate": 0.40,
            "high_confidence_reject_count": 0, "low_confidence_approve_count": 0,
        }])
        consistency = _make_consistency([])
        annotations = _make_annotations([])
        log = _make_action_log([])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        overrides = [i for i in result["reviewer_pattern_insights"] if i["insight_type"] == "high_override_tendency"]
        assert len(overrides) >= 1

    def test_strong_machine_alignment_detected(self):
        """Confirm high confirmation + low override triggers machine_alignment."""
        cfg = PipelineConfig(
            reviewer_pattern_insights_enabled=True,
            reviewer_confirmation_rate_strong_threshold=0.75,
        )
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.05,
            "rejection_rate": 0.10, "confirmation_rate": 0.85,
            "high_confidence_reject_count": 0, "low_confidence_approve_count": 0,
        }])
        consistency = _make_consistency([])
        annotations = _make_annotations([])
        log = _make_action_log([])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        alignment = [i for i in result["reviewer_pattern_insights"] if i["insight_type"] == "strong_machine_alignment"]
        assert len(alignment) >= 1

    def test_low_consistency_insight_detected(self):
        """Confirm low consistency_score triggers low_consistency_behavior."""
        cfg = PipelineConfig(
            reviewer_pattern_insights_enabled=True,
            reviewer_consistency_low_threshold=0.55,
            minimum_events_for_reviewer_profile=5,
        )
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.10,
            "rejection_rate": 0.10, "confirmation_rate": 0.80,
            "high_confidence_reject_count": 0, "low_confidence_approve_count": 0,
        }])
        consistency = _make_consistency([{
            "reviewer_id": "r1", "consistency_score": 0.30, "consistency_band": "low",
        }])
        annotations = _make_annotations([])
        log = _make_action_log([])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        low_consistency = [i for i in result["reviewer_pattern_insights"] if i["insight_type"] == "low_consistency_behavior"]
        assert len(low_consistency) >= 1

    def test_confidence_mismatch_insight_detected(self):
        """Confirm high-confidence rejects or low-confidence approves trigger mismatch."""
        cfg = PipelineConfig(reviewer_pattern_insights_enabled=True)
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.10,
            "rejection_rate": 0.20, "confirmation_rate": 0.70,
            "high_confidence_reject_count": 2, "low_confidence_approve_count": 1,
        }])
        consistency = _make_consistency([])
        annotations = _make_annotations([])
        log = _make_action_log([])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        mismatch = [i for i in result["reviewer_pattern_insights"] if i["insight_type"] == "confidence_threshold_mismatch"]
        assert len(mismatch) >= 1

    def test_annotation_sensitive_insight_detected(self):
        """Confirm reviewer consistently reacting to specific tags triggers annotation-sensitive."""
        cfg = PipelineConfig(reviewer_pattern_insights_enabled=True)
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.10,
            "rejection_rate": 0.10, "confirmation_rate": 0.80,
            "high_confidence_reject_count": 0, "low_confidence_approve_count": 0,
        }])
        consistency = _make_consistency([])
        annotations = _make_annotations(["a", "b"], tags_map={"a": ["high_interest"], "b": ["high_interest"]})
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        ann_sensitive = [i for i in result["reviewer_pattern_insights"] if i["insight_type"] == "annotation_sensitive_pattern"]
        assert len(ann_sensitive) >= 1

    def test_insufficient_volume_insight_detected(self):
        """Confirm too few events triggers insufficient_review_volume."""
        cfg = PipelineConfig(
            reviewer_pattern_insights_enabled=True,
            minimum_events_for_reviewer_profile=5,
        )
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 2, "override_rate": 0.0,
            "rejection_rate": 0.0, "confirmation_rate": 1.0,
            "high_confidence_reject_count": 0, "low_confidence_approve_count": 0,
        }])
        consistency = _make_consistency([])
        annotations = _make_annotations([])
        log = _make_action_log([])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        insufficient = [i for i in result["reviewer_pattern_insights"] if i["insight_type"] == "insufficient_review_volume"]
        assert len(insufficient) >= 1

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same insight ordering."""
        cfg = PipelineConfig(reviewer_pattern_insights_enabled=True)
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.50,
            "rejection_rate": 0.10, "confirmation_rate": 0.40,
            "high_confidence_reject_count": 0, "low_confidence_approve_count": 0,
        }])
        consistency = _make_consistency([])
        annotations = _make_annotations([])
        log = _make_action_log([])

        r1 = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)
        r2 = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        types1 = [i["insight_type"] for i in r1["reviewer_pattern_insights"]]
        types2 = [i["insight_type"] for i in r2["reviewer_pattern_insights"]]
        assert types1 == types2

    def test_max_insights_respected(self):
        """Confirm max_reviewer_pattern_insights_per_run cap is applied."""
        cfg = PipelineConfig(
            reviewer_pattern_insights_enabled=True,
            max_reviewer_pattern_insights_per_run=1,
        )
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.50,
            "rejection_rate": 0.50, "confirmation_rate": 0.0,
            "high_confidence_reject_count": 2, "low_confidence_approve_count": 2,
        }])
        consistency = _make_consistency([{
            "reviewer_id": "r1", "consistency_score": 0.30, "consistency_band": "low",
        }])
        annotations = _make_annotations([])
        log = _make_action_log([])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        assert len(result["reviewer_pattern_insights"]) <= 1

    def test_artifact_written(self, tmp_path: Path):
        """Confirm reviewer_pattern_insights_summary.json written."""
        cfg = PipelineConfig(reviewer_pattern_insights_enabled=True)
        analytics = _make_analytics([{
            "reviewer_id": "r1", "total_action_events": 10, "override_rate": 0.50,
            "rejection_rate": 0.10, "confirmation_rate": 0.40,
            "high_confidence_reject_count": 0, "low_confidence_approve_count": 0,
        }])
        consistency = _make_consistency([])
        annotations = _make_annotations([])
        log = _make_action_log([])

        result = build_reviewer_pattern_insights(analytics, consistency, annotations, log, config=cfg)

        from football_pipeline.io import write_reviewer_pattern_insights_summary
        write_reviewer_pattern_insights_summary(tmp_path / "reviewer_pattern_insights_summary.json", result)

        data = json.loads((tmp_path / "reviewer_pattern_insights_summary.json").read_text(encoding="utf-8"))
        assert "reviewer_pattern_insights" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(reviewer_pattern_insights_enabled=False)
        result = build_reviewer_pattern_insights({}, {}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "reviewer_pattern_insights_disabled"
        assert result["reviewer_pattern_insights"] == []
