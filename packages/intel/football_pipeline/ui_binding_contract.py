"""
UI Binding Contract — Batch 110

Produces one versioned contract object with explicit top-level sections for all
major UI screens. Deterministic, compact, UI-safe, with schema notes and field
guarantees for frontend consumers.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import PipelineConfig


def build_ui_binding_contract(
    *,
    operator_dashboard_summary: dict[str, Any] | None = None,
    reviewer_inbox_summary: dict[str, Any] | None = None,
    review_queue_summary: dict[str, Any] | None = None,
    final_review_surface_summary: dict[str, Any] | None = None,
    review_evidence_cards_summary: dict[str, Any] | None = None,
    review_annotations_summary: dict[str, Any] | None = None,
    review_execution_console_summary: dict[str, Any] | None = None,
    review_execution_confirmation_summary: dict[str, Any] | None = None,
    review_execution_receipt_summary: dict[str, Any] | None = None,
    review_session_plans_summary: dict[str, Any] | None = None,
    review_session_plan_presets_summary: dict[str, Any] | None = None,
    unified_audit_timeline_summary: dict[str, Any] | None = None,
    dashboard_view_model: dict[str, Any] | None = None,
    review_queue_view_model: dict[str, Any] | None = None,
    reviewer_inbox_view_model: dict[str, Any] | None = None,
    reel_detail_view_model: dict[str, Any] | None = None,
    execution_console_view_model: dict[str, Any] | None = None,
    session_plan_view_model: dict[str, Any] | None = None,
    audit_timeline_view_model: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build versioned UI binding contract from screen models."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_binding_contract_enabled:
        return {
            "contract": None,
            "blockers": [{"reason": "ui_binding_contract_disabled"}],
            "summary_stats": {},
        }

    # Check if any screen models available.
    screen_models = {
        "dashboard": dashboard_view_model,
        "review_queue": review_queue_view_model,
        "reviewer_inbox": reviewer_inbox_view_model,
        "reel_detail_index": reel_detail_view_model,
        "execution_console": execution_console_view_model,
        "session_plans": session_plan_view_model,
        "audit_timeline": audit_timeline_view_model,
    }

    if not any(v for v in screen_models.values()):
        return {
            "contract": None,
            "blockers": [{"reason": "no_screen_models_available"}],
            "summary_stats": {},
        }

    # Schema notes.
    enum_maps = {
        "priority": {
            "review_needed": "needs_review",
            "newly_added": "new",
            "material_change": "changed",
            "review_confirmed": "confirmed",
            "review_rejected": "rejected",
            "claimed_by_me_review_needed": "my_claim",
            "claimed_by_other_reviewer": "claimed_by_other",
            "expired_claim_review_needed": "expired_claim",
        },
        "boosted_priority": {
            "urgent": "urgent",
            "very_high": "high",
            "high": "high",
            "normal": "normal",
            "low": "low",
        },
        "review_status": {
            "unreviewed": "pending",
            "approved": "approved",
            "rejected": "rejected",
            "overridden_for_export": "overridden",
        },
        "workload_band": {
            "very_high": "overloaded",
            "high": "high",
            "medium": "medium",
            "low": "low",
            "idle": "idle",
        },
    }

    field_guarantees = {
        "dashboard.hero_metrics": "always present, may contain zeros",
        "review_queue.queue_cards": "always present, may be empty",
        "reviewer_inbox.my_claims": "always present, may be empty",
        "reel_detail_index.entries": "keyed by candidate_key, may be empty",
        "execution_console.checklist": "always present when console model available",
        "audit_timeline.event_cards": "ordered deterministically",
    }

    schema_notes = {}
    if config.include_schema_notes_in_ui_contract:
        schema_notes["enum_maps"] = enum_maps
    if config.include_field_guarantees_in_ui_contract:
        schema_notes["field_guarantees"] = field_guarantees

    contract = {
        "contract_version": config.ui_contract_version,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "screen_models": {k: v for k, v in screen_models.items() if v is not None},
        "schema_notes": schema_notes,
    }

    return {
        "contract": contract,
        "blockers": [],
        "summary_stats": {
            "total_screen_models": sum(1 for v in screen_models.values() if v is not None),
        },
    }
