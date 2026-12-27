"""
Batch 97: Structured Review Annotations and Tags Tests

Tests annotation initialization, merge persistence, updates, tag validation,
batch operations, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_annotations import (
    initialize_review_annotations,
    load_review_annotations,
    merge_review_annotations,
    apply_annotation_update,
    apply_batch_annotation_updates,
    build_review_annotations_summary,
    ALL_SUPPORTED_TAGS,
    _validate_tags,
)


def _make_surface(keys: list[str]) -> dict[str, Any]:
    entries = []
    for i, key in enumerate(keys):
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": i == 0,
            "final_reel_rank": i + 1,
            "refined_candidate_confidence": 0.9 - i * 0.1,
            "concise_decision_rationale": f"Rationale for {key}.",
        })
    return {"all_review_entries": entries}


class TestBatch97ReviewAnnotations:
    """Test structured review annotations and tags."""

    def test_initialize_review_annotations(self):
        """Confirm new annotations have correct default structure."""
        cfg = PipelineConfig(review_annotations_enabled=True)
        surface = _make_surface(["a", "b"])
        result = initialize_review_annotations(surface, reviewer_id="r1", config=cfg)

        assert len(result["annotation_records"]) == 2
        rec = result["annotation_records"][0]
        assert rec["representative_candidate_key"] == "a"
        assert rec["annotation_tags"] == []
        assert rec["annotation_status"] == "draft"
        assert rec["annotated_by_reviewer_id"] is None
        assert "annotation_created_at" in rec
        assert "annotation_updated_at" in rec
        # Check flags exist.
        flags = rec["annotation_flags"]
        assert "flag_publish_ready" in flags
        assert "flag_needs_manual_review" in flags
        assert flags["flag_publish_ready"] is False

    def test_merge_review_annotations_preserves_existing_data(self, tmp_path: Path):
        """Confirm merge preserves prior tags/flags for matching candidates."""
        cfg = PipelineConfig(review_annotations_enabled=True)
        surface = _make_surface(["a", "b"])

        # Initialize first.
        initial = initialize_review_annotations(surface, reviewer_id="r1", config=cfg)

        # Manually set tags on "a".
        for rec in initial["annotation_records"]:
            if rec["representative_candidate_key"] == "a":
                rec["annotation_tags"] = ["goal_candidate", "high_interest"]
                rec["annotation_summary"] = "Strong goal candidate."
                rec["annotation_flags"]["flag_contains_strong_evidence"] = True

        # Write and reload.
        from football_pipeline.io import write_review_annotations_summary
        write_review_annotations_summary(tmp_path / "review_annotations_summary.json", initial)
        prior = load_review_annotations(tmp_path / "review_annotations_summary.json")
        assert prior is not None

        # Merge with same surface.
        merged = merge_review_annotations(prior, surface, reviewer_id="r2", config=cfg)

        # "a" should preserve tags.
        a_rec = [r for r in merged["annotation_records"] if r["representative_candidate_key"] == "a"][0]
        assert a_rec["annotation_tags"] == ["goal_candidate", "high_interest"]
        assert a_rec["annotation_summary"] == "Strong goal candidate."
        assert a_rec["annotation_flags"]["flag_contains_strong_evidence"] is True

    def test_new_candidates_get_fresh_annotations(self):
        """Confirm candidates not in prior annotations get fresh records."""
        cfg = PipelineConfig(review_annotations_enabled=True)

        # Prior has only "a".
        prior = initialize_review_annotations(_make_surface(["a"]), reviewer_id="r1", config=cfg)

        # Current surface has "a" and "b".
        current_surface = _make_surface(["a", "b"])
        merged = merge_review_annotations(prior, current_surface, reviewer_id="r1", config=cfg)

        keys = [r["representative_candidate_key"] for r in merged["annotation_records"]]
        assert "a" in keys
        assert "b" in keys

        # "b" should be fresh (draft, no tags).
        b_rec = [r for r in merged["annotation_records"] if r["representative_candidate_key"] == "b"][0]
        assert b_rec["annotation_status"] == "draft"
        assert b_rec["annotation_tags"] == []

    def test_removed_candidates_dropped_on_merge(self):
        """Confirm candidates no longer in surface are dropped."""
        cfg = PipelineConfig(review_annotations_enabled=True)
        prior = initialize_review_annotations(_make_surface(["a", "b", "c"]), reviewer_id="r1", config=cfg)

        # Current surface only has "a" and "c".
        current_surface = _make_surface(["a", "c"])
        merged = merge_review_annotations(prior, current_surface, reviewer_id="r1", config=cfg)

        keys = [r["representative_candidate_key"] for r in merged["annotation_records"]]
        assert "a" in keys
        assert "b" not in keys
        assert "c" in keys

    def test_apply_annotation_update_tags_and_flags(self):
        """Confirm tags and flags update correctly."""
        cfg = PipelineConfig(review_annotations_enabled=True)
        surface = _make_surface(["a"])
        records = initialize_review_annotations(surface, reviewer_id="r1", config=cfg)

        updated = apply_annotation_update(
            records, candidate_key="a",
            update_payload={
                "annotation_tags": ["goal_candidate", "high_interest"],
                "annotation_flags": {"flag_contains_strong_evidence": True, "flag_machine_selected": True},
                "annotation_summary": "Test summary.",
            },
            reviewer_id="r2", action_timestamp="2025-01-01T00:00:00.000000Z",
            config=cfg,
        )

        a_rec = [r for r in updated["annotation_records"] if r["representative_candidate_key"] == "a"][0]
        assert a_rec["annotation_tags"] == ["goal_candidate", "high_interest"]
        assert a_rec["annotation_flags"]["flag_contains_strong_evidence"] is True
        assert a_rec["annotation_flags"]["flag_machine_selected"] is True
        assert a_rec["annotation_summary"] == "Test summary."
        assert a_rec["annotated_by_reviewer_id"] == "r2"

    def test_apply_annotation_update_respects_tag_limits(self):
        """Confirm max_annotation_tags_per_reel is enforced."""
        cfg = PipelineConfig(review_annotations_enabled=True, max_annotation_tags_per_reel=3)
        surface = _make_surface(["a"])
        records = initialize_review_annotations(surface, reviewer_id="r1", config=cfg)

        updated = apply_annotation_update(
            records, candidate_key="a",
            update_payload={
                "annotation_tags": ["goal_candidate", "high_interest", "replay_heavy", "crowd_reaction", "multi_angle"],
            },
            reviewer_id="r1", config=cfg,
        )

        a_rec = [r for r in updated["annotation_records"] if r["representative_candidate_key"] == "a"][0]
        assert len(a_rec["annotation_tags"]) == 3

    def test_custom_tags_blocked_when_disabled(self):
        """Confirm unsupported tags are filtered when custom tags disabled."""
        cfg = PipelineConfig(review_annotations_enabled=True, review_annotations_allow_custom_tags=False)
        surface = _make_surface(["a"])
        records = initialize_review_annotations(surface, reviewer_id="r1", config=cfg)

        updated = apply_annotation_update(
            records, candidate_key="a",
            update_payload={
                "annotation_tags": ["goal_candidate", "some_custom_tag_xyz"],
            },
            reviewer_id="r1", config=cfg,
        )

        a_rec = [r for r in updated["annotation_records"] if r["representative_candidate_key"] == "a"][0]
        assert a_rec["annotation_tags"] == ["goal_candidate"]
        assert "some_custom_tag_xyz" not in a_rec["annotation_tags"]

    def test_batch_annotation_updates(self):
        """Confirm multiple annotation updates applied sequentially."""
        cfg = PipelineConfig(review_annotations_enabled=True)
        surface = _make_surface(["a", "b"])
        records = initialize_review_annotations(surface, reviewer_id="r1", config=cfg)

        updates = [
            {"representative_candidate_key": "a", "annotation_tags": ["goal_candidate"], "annotation_summary": "Note for a."},
            {"representative_candidate_key": "b", "annotation_tags": ["dribble_candidate"], "annotation_summary": "Note for b."},
        ]

        updated = apply_batch_annotation_updates(
            records, updates, reviewer_id="r1", action_timestamp="2025-01-01T00:00:00.000000Z", config=cfg,
        )

        a_rec = [r for r in updated["annotation_records"] if r["representative_candidate_key"] == "a"][0]
        b_rec = [r for r in updated["annotation_records"] if r["representative_candidate_key"] == "b"][0]
        assert a_rec["annotation_tags"] == ["goal_candidate"]
        assert b_rec["annotation_tags"] == ["dribble_candidate"]
        assert a_rec["annotation_summary"] == "Note for a."
        assert b_rec["annotation_summary"] == "Note for b."

    def test_annotation_summary_written(self, tmp_path: Path):
        """Confirm annotation summary file written with correct structure."""
        cfg = PipelineConfig(review_annotations_enabled=True)
        surface = _make_surface(["a", "b"])
        records = initialize_review_annotations(surface, reviewer_id="r1", config=cfg)

        summary = build_review_annotations_summary(records, config=cfg)

        from football_pipeline.io import write_review_annotations_summary
        write_review_annotations_summary(tmp_path / "review_annotations_summary.json", summary)

        data = json.loads((tmp_path / "review_annotations_summary.json").read_text(encoding="utf-8"))
        assert "annotation_records" in data
        assert "summary_stats" in data
        assert data["summary_stats"]["total_records"] == 2

    def test_backward_compat_when_annotations_disabled(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_annotations_enabled=False)
        surface = _make_surface(["a"])

        result = initialize_review_annotations(surface, reviewer_id="r1", config=cfg)
        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_annotations_disabled"
        assert result["annotation_records"] == []
