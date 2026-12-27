"""
Batch 98: Review Smart Filters Tests

Tests system-generated filter creation, expected built-in filters,
match counts, deterministic ordering, disabled mode, and artifact writing.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_smart_filters import build_review_smart_filters


def _make_annotations(keys: list[str], tags_map: dict[str, list[str]] | None = None, flags_map: dict[str, dict] | None = None) -> dict[str, Any]:
    records = []
    for key in keys:
        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "annotation_tags": (tags_map or {}).get(key, []),
            "annotation_flags": (flags_map or {}).get(key, {
                "flag_publish_ready": False, "flag_needs_manual_review": False,
                "flag_needs_identity_verification": False, "flag_needs_trim": False,
                "flag_contains_strong_evidence": False, "flag_machine_selected": False,
                "flag_human_selected": False, "flag_decision_changed_by_review": False,
            }),
            "annotation_summary": None,
            "annotation_status": "draft",
            "annotated_by_reviewer_id": None,
            "annotation_created_at": "2025-01-01T00:00:00.000000Z",
            "annotation_updated_at": "2025-01-01T00:00:00.000000Z",
        })
    return {"annotation_records": records}


def _make_evidence_cards(keys: list[str], conf_map: dict[str, float] | None = None, risk_map: dict[str, list[str]] | None = None, selected_map: dict[str, bool] | None = None, effective_map: dict[str, bool] | None = None, badges_map: dict[str, list[str]] | None = None) -> dict[str, Any]:
    cards = []
    for key in keys:
        conf = (conf_map or {}).get(key, 0.70)
        selected = (selected_map or {}).get(key, key == "a")
        effective = (effective_map or {}).get(key, selected)
        badges = (badges_map or {}).get(key, ["high_confidence"] if conf >= 0.70 else [])
        cards.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "final_reel_rank": 1,
            "final_reel_score": 0.9,
            "refined_candidate_confidence": conf,
            "selected_for_export": selected,
            "effective_selected_for_export": effective,
            "review_status": "unreviewed",
            "review_priority": "unassigned_needs_review",
            "review_badges": badges,
            "assignment_status": "unassigned",
            "delta_reasons": [],
            "machine_decision_summary": "Test.",
            "human_decision_summary": "Unreviewed.",
            "evidence_points": [],
            "risk_points": (risk_map or {}).get(key, []),
            "recommended_reviewer_focus": "confirm_export",
            "presented_reel_path": f"/path/{key}.mp4",
            "final_export_path": None,
        })
    return {"evidence_cards": cards}


def _make_queue(keys: list[str], changed_map: dict[str, bool] | None = None, status_map: dict[str, str] | None = None, delta_map: dict[str, list[str]] | None = None) -> dict[str, Any]:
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
            "confidence": 0.70,
            "rank": 1,
            "rationale": "",
        })
    return {"all_queue_entries": entries}


class TestBatch98ReviewSmartFilters:
    """Test review smart filter generation."""

    def test_smart_filters_generated(self):
        """Confirm smart filters are generated."""
        cfg = PipelineConfig(review_smart_filters_enabled=True)
        annotations = _make_annotations(["a", "b"])
        cards = _make_evidence_cards(["a", "b"], conf_map={"a": 0.85, "b": 0.75})
        queue = _make_queue(["a", "b"])

        result = build_review_smart_filters(annotations, cards, queue, config=cfg)

        assert len(result["smart_filters"]) == 10  # All 10 built-in filters

    def test_expected_builtin_filters_present(self):
        """Confirm all 10 required built-in filters are present."""
        cfg = PipelineConfig(review_smart_filters_enabled=True)
        annotations = _make_annotations(["a", "b"])
        cards = _make_evidence_cards(["a", "b"])
        queue = _make_queue(["a", "b"])

        result = build_review_smart_filters(annotations, cards, queue, config=cfg)

        expected_ids = {
            "smart_high_confidence_unreviewed",
            "smart_low_confidence_selected",
            "smart_override_candidates",
            "smart_identity_check_required",
            "smart_manual_trim_required",
            "smart_publish_ready_candidates",
            "smart_material_change_recheck",
            "smart_assigned_to_me_high_priority",
            "smart_excluded_but_high_interest",
            "smart_stable_low_priority_archive",
        }
        actual_ids = {f["filter_id"] for f in result["smart_filters"]}
        assert expected_ids == actual_ids

    def test_match_counts_correct(self):
        """Confirm match counts reflect actual matching candidates."""
        cfg = PipelineConfig(review_smart_filters_enabled=True)
        # Set up "a" as high confidence unreviewed.
        annotations = _make_annotations(["a", "b"])
        cards = _make_evidence_cards(["a", "b"], conf_map={"a": 0.85, "b": 0.30})
        queue = _make_queue(["a", "b"], status_map={"a": "unreviewed", "b": "unreviewed"})

        result = build_review_smart_filters(annotations, cards, queue, config=cfg)

        hc_filter = [f for f in result["smart_filters"] if f["filter_id"] == "smart_high_confidence_unreviewed"][0]
        assert hc_filter["match_count"] == 1
        assert "a" in hc_filter["matching_candidate_keys"]

        lc_filter = [f for f in result["smart_filters"] if f["filter_id"] == "smart_low_confidence_selected"][0]
        # "b" has low conf but not selected, so 0.
        assert lc_filter["match_count"] == 0

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same filter ordering."""
        cfg = PipelineConfig(review_smart_filters_enabled=True)
        annotations = _make_annotations(["a", "b"])
        cards = _make_evidence_cards(["a", "b"])
        queue = _make_queue(["a", "b"])

        r1 = build_review_smart_filters(annotations, cards, queue, config=cfg)
        r2 = build_review_smart_filters(annotations, cards, queue, config=cfg)

        ids1 = [f["filter_id"] for f in r1["smart_filters"]]
        ids2 = [f["filter_id"] for f in r2["smart_filters"]]
        assert ids1 == ids2

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_smart_filters_enabled=False)
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])
        queue = _make_queue(["a"])

        result = build_review_smart_filters(annotations, cards, queue, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_smart_filters_disabled"
        assert result["smart_filters"] == []

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_smart_filters_summary.json written correctly."""
        cfg = PipelineConfig(review_smart_filters_enabled=True)
        annotations = _make_annotations(["a", "b"])
        cards = _make_evidence_cards(["a", "b"])
        queue = _make_queue(["a", "b"])

        result = build_review_smart_filters(annotations, cards, queue, config=cfg)

        from football_pipeline.io import write_review_smart_filters_summary
        write_review_smart_filters_summary(tmp_path / "review_smart_filters_summary.json", result)

        data = json.loads((tmp_path / "review_smart_filters_summary.json").read_text(encoding="utf-8"))
        assert "smart_filters" in data
        assert "summary_stats" in data
        assert data["summary_stats"]["total_filters"] == 10
