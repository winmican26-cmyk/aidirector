"""
Batch 98: Review Queue Boosts Tests

Tests evidence-aware queue priority boosts, deterministic boosted_priority
assignment, strong override suggestion boost, stable low-priority sink,
boost reasons, disabled mode, and artifact writing.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_queue_boosts import build_review_queue_boosts


def _make_queue(keys: list[str], status_map: dict[str, str] | None = None, changed_map: dict[str, bool] | None = None, delta_map: dict[str, list[str]] | None = None, selected_map: dict[str, bool] | None = None, conf_map: dict[str, float] | None = None) -> dict[str, Any]:
    entries = []
    for key in keys:
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_state": (status_map or {}).get(key, "unreviewed"),
            "queue_priority": "review_needed",
            "changed_since_last_run": (changed_map or {}).get(key, False),
            "delta_reasons": (delta_map or {}).get(key, []),
            "selected_for_export": (selected_map or {}).get(key, key == "a"),
            "effective_selected_for_export": (selected_map or {}).get(key, key == "a"),
            "confidence": (conf_map or {}).get(key, 0.70),
            "rank": 1,
            "rationale": "",
        })
    return {"all_queue_entries": entries}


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
            "annotation_status": "draft",
            "annotated_by_reviewer_id": None,
            "annotation_created_at": "2025-01-01T00:00:00.000000Z",
            "annotation_updated_at": "2025-01-01T00:00:00.000000Z",
        })
    return {"annotation_records": records}


def _make_evidence_cards(keys: list[str], conf_map: dict[str, float] | None = None, risk_map: dict[str, list[str]] | None = None, badges_map: dict[str, list[str]] | None = None) -> dict[str, Any]:
    cards = []
    for key in keys:
        conf = (conf_map or {}).get(key, 0.70)
        badges = (badges_map or {}).get(key, [])
        cards.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf,
            "selected_for_export": key == "a",
            "effective_selected_for_export": key == "a",
            "review_status": "unreviewed",
            "review_priority": "review_needed",
            "review_badges": badges,
            "assignment_status": "unassigned",
            "delta_reasons": [],
            "evidence_points": [],
            "risk_points": (risk_map or {}).get(key, []),
            "recommended_reviewer_focus": "confirm_export",
        })
    return {"evidence_cards": cards}


def _make_override_suggestions(suggestions: list[dict[str, Any]]) -> dict[str, Any]:
    return {"override_suggestions": suggestions}


class TestBatch98ReviewQueueBoosts:
    """Test review queue boost generation."""

    def test_boosted_queue_generated(self):
        """Confirm boosted queue entries are generated."""
        cfg = PipelineConfig(review_queue_boosts_enabled=True)
        queue = _make_queue(["a", "b"])
        annotations = _make_annotations(["a", "b"])
        cards = _make_evidence_cards(["a", "b"])
        suggestions = _make_override_suggestions([])

        result = build_review_queue_boosts(queue, annotations, cards, suggestions, config=cfg)

        assert len(result["boosted_queue_entries"]) == 2
        entry = result["boosted_queue_entries"][0]
        assert "boost_score" in entry
        assert "boost_reasons" in entry
        assert "boosted_priority" in entry
        assert "boost_applied" in entry

    def test_urgent_high_normal_low_priorities_assigned_deterministically(self):
        """Confirm boosted_priority values are assigned based on boost score."""
        cfg = PipelineConfig(review_queue_boosts_enabled=True)

        # Create a strong override suggestion for "a".
        suggestions = _make_override_suggestions([{
            "representative_candidate_key": "a",
            "suggestion_type": "suggest_include_despite_exclusion",
            "suggestion_strength": "strong",
        }])

        queue = _make_queue(["a", "b", "c"])
        annotations = _make_annotations(["a", "b", "c"])
        cards = _make_evidence_cards(["a", "b", "c"])

        result = build_review_queue_boosts(queue, annotations, cards, suggestions, config=cfg)

        entries = result["boosted_queue_entries"]
        a_entry = [e for e in entries if e["representative_candidate_key"] == "a"][0]
        # Strong override gives +50 = urgent.
        assert a_entry["boosted_priority"] == "urgent"
        assert a_entry["boost_applied"] is True

        # "b" and "c" should be normal (no boost triggers).
        for key in ("b", "c"):
            entry = [e for e in entries if e["representative_candidate_key"] == key][0]
            assert entry["boosted_priority"] == "normal"
            assert entry["boost_applied"] is False

    def test_strong_override_suggestion_boosts_priority(self):
        """Confirm strong override suggestion gives urgent priority."""
        cfg = PipelineConfig(review_queue_boosts_enabled=True)
        suggestions = _make_override_suggestions([{
            "representative_candidate_key": "a",
            "suggestion_type": "suggest_include_despite_exclusion",
            "suggestion_strength": "strong",
        }])
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        result = build_review_queue_boosts(queue, annotations, cards, suggestions, config=cfg)

        a_entry = result["boosted_queue_entries"][0]
        assert a_entry["boosted_priority"] == "urgent"
        assert a_entry["boost_score"] >= 50

    def test_stable_low_priority_entries_sink(self):
        """Confirm stable reviewed low-confidence excluded items get low priority."""
        cfg = PipelineConfig(review_queue_boosts_enabled=True)
        queue = _make_queue(["a"], status_map={"a": "rejected"}, selected_map={"a": False}, conf_map={"a": 0.30})
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"], conf_map={"a": 0.30})
        suggestions = _make_override_suggestions([])

        result = build_review_queue_boosts(queue, annotations, cards, suggestions, config=cfg)

        a_entry = result["boosted_queue_entries"][0]
        # Both rules 6 and 7 should trigger: -20 + -30 = -50 = low.
        assert a_entry["boosted_priority"] == "low"
        assert a_entry["boost_applied"] is True

    def test_boost_reasons_populated(self):
        """Confirm boost_reasons explain why boost was applied."""
        cfg = PipelineConfig(review_queue_boosts_enabled=True)
        suggestions = _make_override_suggestions([{
            "representative_candidate_key": "a",
            "suggestion_type": "suggest_identity_check",
            "suggestion_strength": "strong",
        }])
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        result = build_review_queue_boosts(queue, annotations, cards, suggestions, config=cfg)

        a_entry = result["boosted_queue_entries"][0]
        assert len(a_entry["boost_reasons"]) > 0
        assert any("identity" in r.lower() for r in a_entry["boost_reasons"])

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_queue_boosts_enabled=False)
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])
        suggestions = _make_override_suggestions([])

        result = build_review_queue_boosts(queue, annotations, cards, suggestions, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_queue_boosts_disabled"
        assert result["boosted_queue_entries"] == []

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_queue_boosts_summary.json written correctly."""
        cfg = PipelineConfig(review_queue_boosts_enabled=True)
        suggestions = _make_override_suggestions([{
            "representative_candidate_key": "a",
            "suggestion_type": "suggest_include_despite_exclusion",
            "suggestion_strength": "strong",
        }])
        queue = _make_queue(["a"])
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        result = build_review_queue_boosts(queue, annotations, cards, suggestions, config=cfg)

        from football_pipeline.io import write_review_queue_boosts_summary
        write_review_queue_boosts_summary(tmp_path / "review_queue_boosts_summary.json", result)

        data = json.loads((tmp_path / "review_queue_boosts_summary.json").read_text(encoding="utf-8"))
        assert "boosted_queue_entries" in data
        assert "summary_stats" in data
        assert data["summary_stats"]["total_entries"] == 1
        assert data["summary_stats"]["total_boosted"] >= 1
