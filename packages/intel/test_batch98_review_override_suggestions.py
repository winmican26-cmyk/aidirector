"""
Batch 98: Review Override Suggestions Tests

Tests deterministic suggestion generation for inclusion/exclusion/second review/
identity check/manual trim/publish readiness, max suggestions, disabled mode,
and artifact writing.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_override_suggestions import build_review_override_suggestions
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
            "annotation_confidence_note": None,
            "annotation_export_note": None,
            "annotation_evidence_note": None,
            "annotation_status": "draft",
            "annotated_by_reviewer_id": None,
            "annotation_created_at": "2025-01-01T00:00:00.000000Z",
            "annotation_updated_at": "2025-01-01T00:00:00.000000Z",
        })
    return {"annotation_records": records}


def _make_evidence_cards(keys: list[str], conf_map: dict[str, float] | None = None, risk_map: dict[str, list[str]] | None = None, focus_map: dict[str, str] | None = None) -> dict[str, Any]:
    cards = []
    for key in keys:
        cards.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "final_reel_rank": 1 if key == "a" else 2,
            "final_reel_score": 0.9 if key == "a" else 0.5,
            "refined_candidate_confidence": (conf_map or {}).get(key, 0.8),
            "selected_for_export": key == "a",
            "effective_selected_for_export": key == "a",
            "review_status": "unreviewed",
            "review_priority": "unassigned_needs_review",
            "review_badges": ["high_confidence"] if (conf_map or {}).get(key, 0.8) >= 0.7 else [],
            "assignment_status": "unassigned",
            "delta_reasons": [],
            "machine_decision_summary": f"Ranked #{1 if key == 'a' else 2}.",
            "human_decision_summary": "Reel remains unreviewed.",
            "evidence_points": [f"Confidence {(conf_map or {}).get(key, 0.8):.3f}."] if (conf_map or {}).get(key, 0) > 0 else [],
            "risk_points": (risk_map or {}).get(key, []),
            "recommended_reviewer_focus": (focus_map or {}).get(key, "confirm_export"),
            "presented_reel_path": f"/path/{key}_presented.mp4",
            "final_export_path": f"/path/{key}_export.mp4" if key == "a" else None,
        })
    return {"evidence_cards": cards}


class TestBatch98ReviewOverrideSuggestions:
    """Test review override suggestion generation."""

    def test_suggestion_generation_works(self):
        """Confirm suggestions are generated from available signals."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a", "b"])
        actions = _make_actions(["a", "b"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        annotations = _make_annotations(["a", "b"], tags_map={"b": ["high_interest"]})
        cards = _make_evidence_cards(["a", "b"], conf_map={"a": 0.85, "b": 0.75})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        assert len(result["override_suggestions"]) > 0

    def test_include_despite_exclusion_suggestion_triggers_correctly(self):
        """Confirm excluded reel with high_interest tag gets inclusion suggestion."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a", "b"])
        actions = _make_actions(["a", "b"], cfg)
        # Make "b" excluded.
        for rec in actions["all_review_actions"]:
            if rec["representative_candidate_key"] == "b":
                rec["original_selected_for_export"] = False
                rec["effective_selected_for_export"] = False
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        # Tag "b" as high_interest.
        annotations = _make_annotations(["a", "b"], tags_map={"b": ["high_interest"]})
        cards = _make_evidence_cards(["a", "b"], conf_map={"a": 0.85, "b": 0.75})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        inclusion_suggestions = [s for s in result["override_suggestions"] if s["suggestion_type"] == "suggest_include_despite_exclusion"]
        assert len(inclusion_suggestions) >= 1
        keys = [s["representative_candidate_key"] for s in inclusion_suggestions]
        assert "b" in keys

    def test_exclude_despite_selection_suggestion_triggers_correctly(self):
        """Confirm selected reel with not_publish_ready tag gets exclusion suggestion."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
            low_confidence_exclusion_suggestion_threshold=0.40,
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        # Tag "a" as not_publish_ready with low confidence.
        annotations = _make_annotations(["a"], tags_map={"a": ["not_publish_ready"]})
        cards = _make_evidence_cards(["a"], conf_map={"a": 0.30}, risk_map={"a": ["Low refined confidence."]})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        exclusion_suggestions = [s for s in result["override_suggestions"] if s["suggestion_type"] == "suggest_exclude_despite_selection"]
        assert len(exclusion_suggestions) >= 1

    def test_second_review_suggestion_triggers_correctly(self):
        """Confirm needs_second_review tag triggers second review suggestion."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        annotations = _make_annotations(["a"], tags_map={"a": ["needs_second_review"]})
        cards = _make_evidence_cards(["a"], conf_map={"a": 0.80})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        second_review = [s for s in result["override_suggestions"] if s["suggestion_type"] == "suggest_second_review"]
        assert len(second_review) >= 1

    def test_identity_check_suggestion_triggers_correctly(self):
        """Confirm needs_identity_check tag triggers identity suggestion."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        annotations = _make_annotations(["a"], tags_map={"a": ["needs_identity_check"]})
        cards = _make_evidence_cards(["a"], conf_map={"a": 0.70})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        identity = [s for s in result["override_suggestions"] if s["suggestion_type"] == "suggest_identity_check"]
        assert len(identity) >= 1

    def test_manual_trim_suggestion_triggers_correctly(self):
        """Confirm needs_manual_trim tag triggers trim suggestion."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        annotations = _make_annotations(["a"], tags_map={"a": ["needs_manual_trim"]})
        cards = _make_evidence_cards(["a"], conf_map={"a": 0.70})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        trim = [s for s in result["override_suggestions"] if s["suggestion_type"] == "suggest_manual_trim"]
        assert len(trim) >= 1

    def test_publish_readiness_suggestion_triggers_correctly(self):
        """Confirm high-confidence selected reel with safe_to_publish tag gets publish suggestion."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        annotations = _make_annotations(["a"], tags_map={"a": ["safe_to_publish"]})
        cards = _make_evidence_cards(["a"], conf_map={"a": 0.85}, risk_map={"a": []})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        publish = [s for s in result["override_suggestions"] if s["suggestion_type"] == "suggest_publish_readiness_check"]
        assert len(publish) >= 1

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same suggestion ordering."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a", "b"])
        actions = _make_actions(["a", "b"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        annotations = _make_annotations(["a", "b"], tags_map={"a": ["safe_to_publish"], "b": ["high_interest"]})
        cards = _make_evidence_cards(["a", "b"], conf_map={"a": 0.85, "b": 0.75})

        r1 = build_review_override_suggestions(surface, actions, queue, annotations, cards, inbox, config=cfg)
        r2 = build_review_override_suggestions(surface, actions, queue, annotations, cards, inbox, config=cfg)

        keys1 = [s["representative_candidate_key"] for s in r1["override_suggestions"]]
        keys2 = [s["representative_candidate_key"] for s in r2["override_suggestions"]]
        assert keys1 == keys2

    def test_max_suggestions_respected(self):
        """Confirm max_override_suggestions_per_run cap is applied."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
            max_override_suggestions_per_run=2,
        )
        surface = _make_surface(["a", "b", "c"])
        actions = _make_actions(["a", "b", "c"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        # All get tags that trigger suggestions.
        annotations = _make_annotations(["a", "b", "c"], tags_map={
            "a": ["safe_to_publish"], "b": ["high_interest"], "c": ["needs_identity_check"],
        })
        cards = _make_evidence_cards(["a", "b", "c"], conf_map={"a": 0.85, "b": 0.75, "c": 0.70})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        assert len(result["override_suggestions"]) <= 2

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_override_suggestions_enabled=False)
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        annotations = _make_annotations(["a"])
        cards = _make_evidence_cards(["a"])

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_override_suggestions_disabled"
        assert result["override_suggestions"] == []

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_override_suggestions_summary.json written correctly."""
        cfg = PipelineConfig(
            review_override_suggestions_enabled=True,
            review_annotations_enabled=True,
            review_evidence_cards_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")
        annotations = _make_annotations(["a"], tags_map={"a": ["safe_to_publish"]})
        cards = _make_evidence_cards(["a"], conf_map={"a": 0.85})

        result = build_review_override_suggestions(
            surface, actions, queue, annotations, cards, inbox, config=cfg,
        )

        from football_pipeline.io import write_review_override_suggestions_summary
        write_review_override_suggestions_summary(tmp_path / "review_override_suggestions_summary.json", result)

        data = json.loads((tmp_path / "review_override_suggestions_summary.json").read_text(encoding="utf-8"))
        assert "override_suggestions" in data
        assert "summary_stats" in data
