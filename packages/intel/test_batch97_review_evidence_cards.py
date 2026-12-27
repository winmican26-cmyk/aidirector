"""
Batch 97: Review Evidence Cards Tests

Tests evidence card generation, deterministic evidence/risk points,
recommended reviewer focus logic, machine/human decision summaries,
stats, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_evidence_cards import (
    build_review_evidence_cards,
    _build_machine_decision_summary,
    _build_human_decision_summary,
    _build_evidence_points,
    _build_risk_points,
    _determine_recommended_reviewer_focus,
    _compute_evidence_card_stats,
)
from football_pipeline.review_actions import build_review_actions_summary
from football_pipeline.review_queue import build_review_queue
from football_pipeline.review_assignment import apply_assignment_action


def _make_surface(keys: list[str]) -> dict[str, Any]:
    entries = []
    for i, key in enumerate(keys):
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": i == 0,
            "final_reel_rank": i + 1,
            "final_reel_score": 0.9 - i * 0.1,
            "refined_candidate_confidence": 0.9 - i * 0.1,
            "concise_decision_rationale": f"Rationale for {key}.",
            "presented_reel_path": f"/path/{key}_presented.mp4",
            "final_export_path": f"/path/{key}_export.mp4" if i == 0 else None,
        })
    return {"all_review_entries": entries}


def _make_actions(keys: list[str], config: PipelineConfig) -> dict[str, Any]:
    surface = _make_surface(keys)
    return build_review_actions_summary(surface, config=config, reviewer_id="r1", action_timestamp="2025-01-01T00:00:00.000000Z")


def _make_queue(actions: dict[str, Any], config: PipelineConfig, reviewer_id: str = "r1") -> dict[str, Any]:
    surface = _make_surface([r["representative_candidate_key"] for r in actions.get("all_review_actions", [])])
    return build_review_queue(surface, actions, reviewer_id=reviewer_id, config=config)


def _make_assignment_summary(actions: dict[str, Any], config: PipelineConfig, reviewer_id: str = "r1") -> dict[str, Any]:
    from football_pipeline.review_assignment_summary import build_review_assignment_summary
    return build_review_assignment_summary(actions, reviewer_id=reviewer_id, now_value="2025-01-01T00:00:00.000000Z", config=config)


def _make_inbox(surface: dict, actions: dict, assignment: dict, queue: dict, config: PipelineConfig, reviewer_id: str = "r1") -> dict[str, Any]:
    from football_pipeline.reviewer_inbox import build_reviewer_inbox
    return build_reviewer_inbox(
        surface, actions, assignment, queue,
        reviewer_id=reviewer_id, config=config,
        now_value="2025-01-01T00:00:00.000000Z",
    )


class TestBatch97ReviewEvidenceCards:
    """Test review evidence card generation."""

    def test_evidence_cards_generated(self):
        """Confirm evidence cards are generated for all reels."""
        cfg = PipelineConfig(
            review_evidence_cards_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a", "b", "c"])
        actions = _make_actions(["a", "b", "c"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_review_evidence_cards(
            surface, actions, queue, assignment, inbox, config=cfg,
        )

        assert len(result["evidence_cards"]) == 3
        card = result["evidence_cards"][0]
        assert "representative_candidate_key" in card
        assert "evidence_points" in card
        assert "risk_points" in card
        assert "recommended_reviewer_focus" in card

    def test_evidence_points_generated_deterministically(self):
        """Confirm evidence points are derived from available signals."""
        cfg = PipelineConfig(
            review_evidence_cards_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_review_evidence_cards(
            surface, actions, queue, assignment, inbox, config=cfg,
        )

        card = result["evidence_cards"][0]
        # Should have at least rank/score/confidence evidence points.
        assert len(card["evidence_points"]) >= 1
        # Points are strings.
        for p in card["evidence_points"]:
            assert isinstance(p, str)

    def test_risk_points_generated_deterministically(self):
        """Confirm risk points are derived from weak/conflicting states."""
        cfg = PipelineConfig(
            review_evidence_cards_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_review_evidence_cards(
            surface, actions, queue, assignment, inbox, config=cfg,
        )

        card = result["evidence_cards"][0]
        # Risk points should be a list of strings.
        for p in card["risk_points"]:
            assert isinstance(p, str)

    def test_recommended_reviewer_focus_assignment_conflict(self):
        """Confirm focus is assignment_conflict when owned by another reviewer."""
        inbox_entry = {
            "assigned_reviewer_id": "r2",
            "assignment_status": "assigned_active",
            "assignment_owned_by_current_reviewer": False,
            "review_priority": "unassigned_needs_review",
            "review_badges": ["claimed_by_other"],
        }
        action_rec = {"review_status": "unreviewed", "effective_selected_for_export": False}
        queue_entry = {"changed_since_last_run": False, "delta_reasons": []}

        focus = _determine_recommended_reviewer_focus(
            review_status="unreviewed", changed=False, assignment_status="assigned_active",
            selected=False, effective_selected=False, confidence=0.7,
            action_rec=action_rec, queue_entry=queue_entry, inbox_entry=inbox_entry,
        )
        assert focus == "review_assignment_conflict"

    def test_recommended_reviewer_focus_human_override(self):
        """Confirm focus is human_override when review_status is overridden."""
        inbox_entry = {
            "assigned_reviewer_id": None,
            "assignment_status": "unassigned",
            "assignment_owned_by_current_reviewer": None,
            "review_priority": "overridden_verify",
            "review_badges": ["overridden"],
        }
        action_rec = {"review_status": "overridden_for_export", "effective_selected_for_export": True, "override_reason": "Strong candidate."}
        queue_entry = {"changed_since_last_run": False, "delta_reasons": []}

        focus = _determine_recommended_reviewer_focus(
            review_status="overridden_for_export", changed=False, assignment_status="unassigned",
            selected=True, effective_selected=True, confidence=0.8,
            action_rec=action_rec, queue_entry=queue_entry, inbox_entry=inbox_entry,
        )
        assert focus == "review_human_override"

    def test_recommended_reviewer_focus_material_change(self):
        """Confirm focus is material_change when delta_reasons present."""
        inbox_entry = {
            "assigned_reviewer_id": None,
            "assignment_status": "unassigned",
            "assignment_owned_by_current_reviewer": None,
            "review_priority": "material_change",
            "review_badges": ["changed"],
        }
        action_rec = {"review_status": "unreviewed", "effective_selected_for_export": True}
        queue_entry = {"changed_since_last_run": True, "delta_reasons": ["machine_decision_changed"]}

        focus = _determine_recommended_reviewer_focus(
            review_status="unreviewed", changed=True, assignment_status="unassigned",
            selected=True, effective_selected=True, confidence=0.8,
            action_rec=action_rec, queue_entry=queue_entry, inbox_entry=inbox_entry,
        )
        assert focus == "review_material_change"

    def test_machine_and_human_decision_summaries_present(self):
        """Confirm machine_decision_summary and human_decision_summary on each card."""
        cfg = PipelineConfig(
            review_evidence_cards_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_review_evidence_cards(
            surface, actions, queue, assignment, inbox, config=cfg,
        )

        card = result["evidence_cards"][0]
        assert "machine_decision_summary" in card
        assert "human_decision_summary" in card
        assert isinstance(card["machine_decision_summary"], str)
        assert isinstance(card["human_decision_summary"], str)
        assert len(card["machine_decision_summary"]) > 0
        assert len(card["human_decision_summary"]) > 0

    def test_card_entry_structure(self):
        """Confirm evidence card entry has all required fields."""
        cfg = PipelineConfig(
            review_evidence_cards_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_review_evidence_cards(
            surface, actions, queue, assignment, inbox, config=cfg,
        )
        card = result["evidence_cards"][0]

        required_fields = [
            "representative_candidate_key", "representative_candidate_label",
            "final_reel_rank", "final_reel_score", "refined_candidate_confidence",
            "selected_for_export", "effective_selected_for_export",
            "review_status", "review_priority", "review_badges",
            "assignment_status", "delta_reasons",
            "machine_decision_summary", "human_decision_summary",
            "evidence_points", "risk_points", "recommended_reviewer_focus",
            "presented_reel_path", "final_export_path",
        ]
        for field in required_fields:
            assert field in card, f"Missing field: {field}"

    def test_evidence_card_stats_correct(self):
        """Confirm stats match the generated cards."""
        cards = [
            {
                "representative_candidate_key": "a", "effective_selected_for_export": True,
                "review_status": "unreviewed", "evidence_points": ["pt1"], "risk_points": ["r1"],
                "recommended_reviewer_focus": "confirm_export",
            },
            {
                "representative_candidate_key": "b", "effective_selected_for_export": False,
                "review_status": "approved", "evidence_points": [], "risk_points": [],
                "recommended_reviewer_focus": "ready_for_publish_check",
            },
        ]

        stats = _compute_evidence_card_stats(cards)
        assert stats["total_cards"] == 2
        assert stats["total_with_evidence_points"] == 1
        assert stats["total_with_risk_points"] == 1
        assert stats["total_selected_for_export"] == 1
        assert stats["total_unreviewed"] == 1

    def test_evidence_cards_summary_written(self, tmp_path: Path):
        """Confirm review_evidence_cards_summary.json written correctly."""
        cfg = PipelineConfig(
            review_evidence_cards_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a", "b"])
        actions = _make_actions(["a", "b"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_review_evidence_cards(
            surface, actions, queue, assignment, inbox, config=cfg,
        )

        from football_pipeline.io import write_review_evidence_cards_summary
        write_review_evidence_cards_summary(tmp_path / "review_evidence_cards_summary.json", result)

        data = json.loads((tmp_path / "review_evidence_cards_summary.json").read_text(encoding="utf-8"))
        assert "evidence_cards" in data
        assert "summary_stats" in data
        assert data["summary_stats"]["total_cards"] == 2

    def test_backward_compat_when_evidence_cards_disabled(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_evidence_cards_enabled=False)
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_review_evidence_cards(
            surface, actions, queue, assignment, inbox, config=cfg,
        )

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_evidence_cards_disabled"
        assert result["evidence_cards"] == []
