"""
Batch 110: UI View Models Tests

Tests dashboard, review queue, reviewer inbox, reel detail, execution console,
session plans, audit timeline, deterministic ordering, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.ui_view_models import (
    build_dashboard_view_model,
    build_review_queue_view_model,
    build_reviewer_inbox_view_model,
    build_reel_detail_view_models,
    build_execution_console_view_model,
    build_session_plan_view_model,
    build_audit_timeline_view_model,
)


def _make_dashboard_summary() -> dict[str, Any]:
    return {
        "dashboard": {
            "job_overview": {"total_reels": 10, "selected_for_export": 3, "excluded_from_export": 7, "pending_review": 4, "reviewed_confirmed": 2, "reviewed_rejected": 1, "reviewed_overridden": 0},
            "review_pressure": {"needs_attention_count": 4, "new_candidates_count": 2, "material_changes_count": 1, "boosted_urgent_count": 1, "conflict_count": 2},
            "assignment_status": {"assigned_active_count": 2, "assigned_expired_count": 0, "unassigned_count": 5, "claimed_by_current_reviewer_count": 1},
            "reviewer_capacity": {"very_high_load_count": 0, "high_load_count": 1, "medium_load_count": 2, "low_load_count": 1, "idle_count": 0},
            "execution_status": {"safe_actions_ready_count": 3, "manual_actions_pending_count": 1, "blocked_actions_count": 0, "receipt_status": "approved_safe_subset_ready"},
            "recent_activity": {"timeline_total_events": 20, "executions_count": 2, "rollbacks_count": 0, "latest_event_time": "2025-01-01T12:00:00Z"},
            "top_attention_candidates": [{"representative_candidate_key": "a", "representative_candidate_label": "A", "review_priority": "review_needed", "refined_candidate_confidence": 0.8, "selected_for_export": True}],
            "top_boosted_candidates": [{"representative_candidate_key": "b", "representative_candidate_label": "B", "boost_score": 0.9, "boost_reasons": ["high confidence"]}],
            "operator_alerts": [{"alert_id": "alert_0", "alert_type": "pending_review_backlog", "alert_severity": "high", "alert_title": "Pending", "alert_summary": "4 reels pending.", "recommended_operator_action": "Review."}],
            "operator_summary_rationale": "Job has 10 reels, 4 pending review.",
        },
        "summary_stats": {},
        "blockers": [],
    }


def _make_queue_summary() -> dict[str, Any]:
    return {
        "all_queue_entries": [
            {"representative_candidate_key": "a", "representative_candidate_label": "A", "queue_priority": "review_needed", "confidence": 0.8, "rank": 1, "selected_for_export": True, "effective_selected_for_export": True, "changed_since_last_run": False, "delta_reasons": []},
            {"representative_candidate_key": "b", "representative_candidate_label": "B", "queue_priority": "newly_added", "confidence": 0.6, "rank": 2, "selected_for_export": False, "effective_selected_for_export": False, "changed_since_last_run": True, "delta_reasons": ["newly_added_candidate"]},
        ],
        "summary": {"pending_count": 1, "confirmed_count": 0, "rejected_count": 0, "overridden_count": 0},
    }


def _make_inbox_summary() -> dict[str, Any]:
    return {
        "reviewer_inbox": {"full_worklist": [
            {"representative_candidate_key": "a", "representative_candidate_label": "A", "assignment_owned_by_current_reviewer": True, "assignment_is_expired": False, "refined_candidate_confidence": 0.8},
            {"representative_candidate_key": "b", "representative_candidate_label": "B", "assignment_owned_by_current_reviewer": None, "assignment_is_expired": False, "refined_candidate_confidence": 0.6},
        ]},
        "summary_stats": {},
        "blockers": [],
    }


def _make_evidence_cards() -> dict[str, Any]:
    return {
        "evidence_cards": [
            {"representative_candidate_key": "a", "evidence_points": ["High confidence."], "risk_points": []},
        ],
    }


def _make_annotations() -> dict[str, Any]:
    return {
        "annotation_records": [
            {"representative_candidate_key": "a", "annotation_tags": ["high_interest"], "annotation_flags": {"flag_publish_ready": True}, "annotation_summary": "Good candidate."},
        ],
    }


def _make_execution_console() -> dict[str, Any]:
    return {
        "execution_console": {
            "planned_actions": [
                {"representative_candidate_key": "a", "representative_candidate_label": "A", "action_name": "approve", "safe_for_execution": True, "requires_manual_confirmation": False},
                {"representative_candidate_key": "b", "representative_candidate_label": "B", "action_name": "review", "safe_for_execution": False, "requires_manual_confirmation": True},
            ],
            "confirmation_checklist": [{"checklist_item_id": "cl_001", "checklist_type": "confirm_safe_batch", "label": "Confirm safe batch.", "required": True}],
        },
    }


def _make_plans_summary() -> dict[str, Any]:
    return {
        "review_session_plans": [
            {"plan_id": "plan_001", "reviewer_id": "r1", "plan_type": "fast_path_approval_session", "plan_priority": "high", "estimated_total_actions": 3, "estimated_safe_batch_actions": 2, "estimated_manual_actions": 1, "target_reel_keys": ["a", "b", "c"]},
        ],
        "summary_stats": {},
        "blockers": [],
    }


def _make_presets_summary() -> dict[str, Any]:
    return {
        "session_plan_presets": [
            {"preset_id": "preset_001", "preset_type": "fast_path_selected_reels", "preset_title": "Fast Path", "preset_description": "Approve fast path.", "recommended_action_count": 2, "included_reel_keys": ["a", "b"], "safe_to_apply_directly": True, "execution_mode": "safe_batch_only"},
        ],
        "summary_stats": {},
        "blockers": [],
    }


def _make_timeline_summary() -> dict[str, Any]:
    return {
        "timeline": {
            "timeline_events": [
                {"event_id": "evt_001", "event_type": "review_action_applied", "event_time": "2025-01-01T10:00:00Z", "severity": "info", "event_summary": "Action applied.", "reviewer_id": "r1", "candidate_key": "a"},
            ],
            "events_by_type": {"review_action_applied": ["evt_001"]},
            "events_by_reviewer": {"r1": ["evt_001"]},
            "events_by_candidate": {"a": ["evt_001"]},
            "timeline_summary": {"total_events": 1, "total_executions": 0, "total_rollbacks": 0, "total_material_outcomes": 0},
            "latest_event_time": "2025-01-01T10:00:00Z",
        },
        "summary_stats": {"total_events": 1},
        "blockers": [],
    }


class TestBatch110UIViewModels:
    """Test UI view model generation."""

    def test_dashboard_model_generates_correctly(self):
        """Confirm dashboard model generates correctly."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        summary = _make_dashboard_summary()
        result = build_dashboard_view_model(summary, config=cfg)

        assert len(result["hero_metrics"]) == 4
        assert result["hero_metrics"][0]["label"] == "Total Reels"
        assert result["hero_metrics"][0]["value"] == 10
        assert len(result["alert_cards"]) == 1
        assert len(result["attention_cards"]) == 1
        assert len(result["boosted_cards"]) == 1

    def test_review_queue_cards_generate_correctly(self):
        """Confirm review queue cards generate correctly."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        summary = _make_queue_summary()
        result = build_review_queue_view_model(summary, config=cfg)

        assert len(result["queue_cards"]) == 2
        card = result["queue_cards"][0]
        assert card["candidate_key"] == "a"
        assert card["priority"] == "needs_review"

    def test_reviewer_inbox_model_generates_correctly(self):
        """Confirm reviewer inbox model generates correctly."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        summary = _make_inbox_summary()
        result = build_reviewer_inbox_view_model(summary, config=cfg)

        assert len(result["my_claims"]) == 1
        assert len(result["unclaimed"]) == 1

    def test_reel_detail_index_includes_paths_evidence_annotations(self):
        """Confirm reel detail index includes paths, evidence, annotations."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        surface = {"all_review_entries": [
            {"representative_candidate_key": "a", "representative_candidate_label": "A", "presented_reel_path": "/path/presented.mp4", "raw_reel_path": "/path/raw.mp4", "final_reel_rank": 1, "final_reel_score": 0.9, "refined_candidate_confidence": 0.8, "review_status": "approved", "concise_decision_rationale": "Good."},
        ]}
        evidence = _make_evidence_cards()
        annotations = _make_annotations()
        result = build_reel_detail_view_models(surface, evidence, annotations, config=cfg)

        assert "a" in result["entries"]
        entry = result["entries"]["a"]
        assert entry["presented_reel_path"] == "/path/presented.mp4"
        assert entry["evidence_points"] == ["High confidence."]
        assert entry["annotations"]["tags"] == ["high_interest"]

    def test_execution_console_model_includes_cards_and_checklist(self):
        """Confirm execution console includes cards and checklist."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        console = _make_execution_console()
        result = build_execution_console_view_model(console, config=cfg)

        assert len(result["executable_cards"]) == 1
        assert len(result["manual_cards"]) == 1
        assert len(result["checklist"]) == 1

    def test_session_plan_model_includes_plan_and_preset_cards(self):
        """Confirm session plan model includes plan and preset cards."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        plans = _make_plans_summary()
        presets = _make_presets_summary()
        result = build_session_plan_view_model(plans, presets, config=cfg)

        assert len(result["plan_cards"]) == 1
        assert len(result["preset_cards"]) == 1
        assert result["plan_cards"][0]["safe_to_apply"] is True

    def test_audit_timeline_model_ordered_correctly(self):
        """Confirm audit timeline model is ordered correctly."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        summary = _make_timeline_summary()
        result = build_audit_timeline_view_model(summary, config=cfg)

        assert len(result["event_cards"]) == 1
        assert result["event_cards"][0]["type"] == "review_action_applied"
        assert result["headline_stats"]["total_events"] == 1

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same output."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        summary = _make_dashboard_summary()
        r1 = build_dashboard_view_model(summary, config=cfg)
        r2 = build_dashboard_view_model(summary, config=cfg)

        assert r1 == r2

    def test_artifact_written(self, tmp_path: Path):
        """Confirm ui_view_models_summary.json written."""
        cfg = PipelineConfig(ui_view_models_enabled=True)
        dashboard = _make_dashboard_summary()
        dashboard_vm = build_dashboard_view_model(dashboard, config=cfg)
        queue = _make_queue_summary()
        queue_vm = build_review_queue_view_model(queue, config=cfg)

        view_models = {"dashboard": dashboard_vm, "review_queue": queue_vm}
        summary = {"view_models": view_models, "summary_stats": {"total_screen_models": len(view_models)}, "blockers": []}

        from football_pipeline.io import write_ui_view_models_summary
        write_ui_view_models_summary(tmp_path / "ui_view_models_summary.json", summary)

        data = json.loads((tmp_path / "ui_view_models_summary.json").read_text(encoding="utf-8"))
        assert "view_models" in data
        assert "dashboard" in data["view_models"]

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns empty models."""
        cfg = PipelineConfig(ui_view_models_enabled=False)
        result = build_dashboard_view_model(None, config=cfg)

        assert result["hero_metrics"] == []
        assert result["summary_text"] == "No dashboard data available."
