"""
Batch 101: Reviewer Fit Matrix Tests

Tests fit matrix generation, deterministic scoring, hard blocks, continuity
preference, overloaded reviewer penalty, low-consistency penalty, artifact
writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.reviewer_fit_matrix import build_reviewer_fit_matrix


def _make_workload(reviewers: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_workloads": reviewers, "summary_stats": {"total_reviewers": len(reviewers)}, "blockers": []}


def _make_analytics(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_analytics": entries, "summary_stats": {"total_reviewers": len(entries)}}


def _make_consistency(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_consistency": entries, "summary_stats": {"total_reviewers": len(entries)}}


def _make_insights(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_pattern_insights": entries, "summary_stats": {"total_insights": len(entries)}}


def _make_queue(keys: list[str], assigned_map: dict[str, str | None] = None, status_map: dict[str, str] = None, changed_map: dict[str, bool] = None, conf_map: dict[str, float] = None, delta_map: dict[str, list[str]] = None) -> dict[str, Any]:
    entries = []
    for key in keys:
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_state": (status_map or {}).get(key, "unreviewed"),
            "queue_priority": "review_needed",
            "changed_since_last_run": (changed_map or {}).get(key, False),
            "delta_reasons": (delta_map or {}).get(key, []),
            "selected_for_export": key == "a",
            "effective_selected_for_export": key == "a",
            "confidence": (conf_map or {}).get(key, 0.70),
            "rank": 1,
            "rationale": "",
            "assigned_reviewer_id": (assigned_map or {}).get(key),
        })
    return {"all_queue_entries": entries}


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


def _make_evidence_cards(keys: list[str]) -> dict[str, Any]:
    cards = []
    for key in keys:
        cards.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": 0.70,
            "selected_for_export": key == "a",
            "effective_selected_for_export": key == "a",
            "review_status": "unreviewed",
            "review_badges": [],
            "evidence_points": [],
            "risk_points": [],
        })
    return {"evidence_cards": cards}


class TestBatch101ReviewerFitMatrix:
    """Test reviewer fit matrix generation."""

    def test_fit_matrix_generates(self):
        """Confirm fit matrix generates with expected structure."""
        cfg = PipelineConfig(reviewer_fit_matrix_enabled=True)
        workload = _make_workload([{"reviewer_id": "r1", "workload_score": 5, "workload_band": "medium"}])
        analytics = _make_analytics([{"reviewer_id": "r1", "reviewer_behavior_profile": "balanced_reviewer"}])
        consistency = _make_consistency([{"reviewer_id": "r1", "consistency_score": 0.70}])
        insights = _make_insights([])
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        result = build_reviewer_fit_matrix(workload, analytics, consistency, insights, queue, annotations, cards, config=cfg)

        assert len(result["reviewer_fit_matrix"]) >= 1
        entry = result["reviewer_fit_matrix"][0]
        assert "fit_score" in entry
        assert "fit_band" in entry
        assert "fit_breakdown" in entry
        assert "hard_blocked" in entry

    def test_fit_scores_deterministic(self):
        """Confirm same inputs produce same fit scores."""
        cfg = PipelineConfig(reviewer_fit_matrix_enabled=True)
        workload = _make_workload([{"reviewer_id": "r1", "workload_score": 5, "workload_band": "medium"}])
        analytics = _make_analytics([{"reviewer_id": "r1", "reviewer_behavior_profile": "balanced_reviewer"}])
        consistency = _make_consistency([{"reviewer_id": "r1", "consistency_score": 0.70}])
        insights = _make_insights([])
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        r1 = build_reviewer_fit_matrix(workload, analytics, consistency, insights, queue, annotations, cards, config=cfg)
        r2 = build_reviewer_fit_matrix(workload, analytics, consistency, insights, queue, annotations, cards, config=cfg)

        assert r1["reviewer_fit_matrix"] == r2["reviewer_fit_matrix"]

    def test_hard_block_respected(self):
        """Confirm insufficient_data profile triggers hard block."""
        cfg = PipelineConfig(reviewer_fit_matrix_enabled=True)
        workload = _make_workload([{"reviewer_id": "r1", "workload_score": 5, "workload_band": "medium"}])
        analytics = _make_analytics([{"reviewer_id": "r1", "reviewer_behavior_profile": "insufficient_data"}])
        consistency = _make_consistency([{"reviewer_id": "r1", "consistency_score": 0.70}])
        insights = _make_insights([])
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        result = build_reviewer_fit_matrix(workload, analytics, consistency, insights, queue, annotations, cards, config=cfg)

        entry = result["reviewer_fit_matrix"][0]
        assert entry["hard_blocked"] is True

    def test_continuity_preference_raises_fit(self):
        """Confirm continuity (current owner) raises fit score."""
        cfg = PipelineConfig(reviewer_fit_matrix_enabled=True)
        workload = _make_workload([{"reviewer_id": "r1", "workload_score": 5, "workload_band": "medium"}])
        analytics = _make_analytics([{"reviewer_id": "r1", "reviewer_behavior_profile": "balanced_reviewer"}])
        consistency = _make_consistency([{"reviewer_id": "r1", "consistency_score": 0.70}])
        insights = _make_insights([])
        # r1 is current owner.
        queue = _make_queue(["a"], assigned_map={"a": "r1"})
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        result = build_reviewer_fit_matrix(workload, analytics, consistency, insights, queue, annotations, cards, config=cfg)

        entry = result["reviewer_fit_matrix"][0]
        # Continuity suitability should boost the score.
        assert entry["fit_breakdown"]["continuity_suitability"] >= 0.8

    def test_overloaded_reviewer_gets_lower_fit(self):
        """Confirm very_high workload band reduces fit score."""
        cfg = PipelineConfig(reviewer_fit_matrix_enabled=True)
        workload_overloaded = _make_workload([{"reviewer_id": "r1", "workload_score": 30, "workload_band": "very_high"}])
        workload_fresh = _make_workload([{"reviewer_id": "r1", "workload_score": 0, "workload_band": "idle"}])
        analytics = _make_analytics([{"reviewer_id": "r1", "reviewer_behavior_profile": "balanced_reviewer"}])
        consistency = _make_consistency([{"reviewer_id": "r1", "consistency_score": 0.70}])
        insights = _make_insights([])
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        r1 = build_reviewer_fit_matrix(workload_overloaded, analytics, consistency, insights, queue, annotations, cards, config=cfg)
        r2 = build_reviewer_fit_matrix(workload_fresh, analytics, consistency, insights, queue, annotations, cards, config=cfg)

        # Overloaded reviewer should have lower fit score.
        assert r1["reviewer_fit_matrix"][0]["fit_score"] < r2["reviewer_fit_matrix"][0]["fit_score"]

    def test_low_consistency_reviewer_penalized_on_material_change_reel(self):
        """Confirm low consistency score reduces fit for any reel type."""
        cfg = PipelineConfig(reviewer_fit_matrix_enabled=True, avoid_low_consistency_reviewers_for_material_change_reels=True)
        workload = _make_workload([{"reviewer_id": "r1", "workload_score": 5, "workload_band": "medium"}])
        analytics = _make_analytics([{"reviewer_id": "r1", "reviewer_behavior_profile": "balanced_reviewer"}])
        consistency_low = _make_consistency([{"reviewer_id": "r1", "consistency_score": 0.20}])
        consistency_high = _make_consistency([{"reviewer_id": "r1", "consistency_score": 0.80}])
        insights = _make_insights([])
        queue = _make_queue(["a"], changed_map={"a": True}, delta_map={"a": ["machine_decision_changed"]})
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        r_low = build_reviewer_fit_matrix(workload, analytics, consistency_low, insights, queue, annotations, cards, config=cfg)
        r_high = build_reviewer_fit_matrix(workload, analytics, consistency_high, insights, queue, annotations, cards, config=cfg)

        # Low consistency should result in lower fit score.
        assert r_low["reviewer_fit_matrix"][0]["fit_score"] < r_high["reviewer_fit_matrix"][0]["fit_score"]

    def test_artifact_written(self, tmp_path: Path):
        """Confirm reviewer_fit_matrix_summary.json written."""
        cfg = PipelineConfig(reviewer_fit_matrix_enabled=True)
        workload = _make_workload([{"reviewer_id": "r1", "workload_score": 5, "workload_band": "medium"}])
        analytics = _make_analytics([{"reviewer_id": "r1", "reviewer_behavior_profile": "balanced_reviewer"}])
        consistency = _make_consistency([{"reviewer_id": "r1", "consistency_score": 0.70}])
        insights = _make_insights([])
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        result = build_reviewer_fit_matrix(workload, analytics, consistency, insights, queue, annotations, cards, config=cfg)

        from football_pipeline.io import write_reviewer_fit_matrix_summary
        write_reviewer_fit_matrix_summary(tmp_path / "reviewer_fit_matrix_summary.json", result)

        data = json.loads((tmp_path / "reviewer_fit_matrix_summary.json").read_text(encoding="utf-8"))
        assert "reviewer_fit_matrix" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(reviewer_fit_matrix_enabled=False)
        result = build_reviewer_fit_matrix({}, {}, {}, {}, {}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "reviewer_fit_matrix_disabled"
        assert result["reviewer_fit_matrix"] == []
