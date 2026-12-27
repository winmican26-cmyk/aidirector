"""
UI Action Contract — Batch 111

Produces one versioned contract object with explicit schemas for all UI write actions,
supported response envelopes, enum maps, field rules, and sample payloads.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import PipelineConfig


def build_ui_action_contract(
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build versioned UI action contract."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_action_contract_enabled:
        return {
            "contract": None,
            "blockers": [{"reason": "ui_action_contract_disabled"}],
            "summary_stats": {},
        }

    from .ui_action_payloads import (
        CONTRACT_VERSION,
        SUPPORTED_REVIEW_ACTIONS,
        SUPPORTED_ASSIGNMENT_ACTIONS,
        SUPPORTED_CONFIRMATION_DECISIONS,
        SUPPORTED_EXECUTION_MODES,
    )
    from .ui_action_responses import SUPPORTED_RESPONSE_TYPES

    # Supported payloads with schema notes.
    supported_payloads = {
        "review_action_submit": {
            "description": "Submit a review action for a candidate.",
            "required_fields": ["candidate_key", "action"],
            "supported_actions": SUPPORTED_REVIEW_ACTIONS,
        },
        "assignment_action_submit": {
            "description": "Submit an assignment action for a candidate.",
            "required_fields": ["candidate_key", "action"],
            "supported_actions": SUPPORTED_ASSIGNMENT_ACTIONS,
        },
        "execution_confirmation_submit": {
            "description": "Submit confirmation decisions for execution console actions.",
            "required_fields": ["console_id", "decisions"],
            "supported_decisions": SUPPORTED_CONFIRMATION_DECISIONS,
        },
        "receipt_execution_submit": {
            "description": "Request receipt execution.",
            "required_fields": ["execution_receipt_id", "execution_mode"],
            "supported_modes": SUPPORTED_EXECUTION_MODES,
        },
        "receipt_rollback_submit": {
            "description": "Request receipt rollback.",
            "required_fields": ["rollback_execution_id"],
        },
        "saved_filter_upsert": {
            "description": "Create or update a saved filter.",
            "required_fields": ["reviewer_id", "name", "criteria"],
        },
        "saved_filter_delete": {
            "description": "Delete a saved filter.",
            "required_fields": ["filter_id", "reviewer_id"],
        },
        "annotation_update": {
            "description": "Update annotations for a candidate.",
            "required_fields": ["candidate_key"],
        },
    }

    # Supported response envelopes.
    supported_response_envelopes = {
        "success": {
            "description": "Action succeeded.",
            "always_includes": ["response_type", "contract_version", "action_type", "status", "message"],
        },
        "error": {
            "description": "Action failed with an error.",
            "always_includes": ["response_type", "contract_version", "action_type", "status", "message", "blockers"],
        },
        "validation_error": {
            "description": "Payload validation failed.",
            "always_includes": ["response_type", "contract_version", "action_type", "status", "message", "field_errors"],
        },
        "preview": {
            "description": "Dry-run preview result.",
            "always_includes": ["response_type", "contract_version", "action_type", "status", "message"],
        },
    }

    # Enum maps.
    enum_maps = {
        "review_actions": SUPPORTED_REVIEW_ACTIONS,
        "assignment_actions": SUPPORTED_ASSIGNMENT_ACTIONS,
        "confirmation_decisions": SUPPORTED_CONFIRMATION_DECISIONS,
        "execution_modes": SUPPORTED_EXECUTION_MODES,
        "response_types": SUPPORTED_RESPONSE_TYPES,
    }

    # Field rules.
    field_rules = {
        "review_action_submit.override_reason": "required when action=override_for_export",
        "review_action_submit.note": "required when action=add_note",
        "execution_confirmation_submit.decisions": "must contain at least one planned action decision",
        "receipt_execution_submit.execution_mode": f"must be one of {SUPPORTED_EXECUTION_MODES}",
        "annotation_update.summary": "may be null, but if present must respect max_annotation_summary_length",
    }

    contract = {
        "contract_version": config.ui_action_contract_version,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "supported_payloads": supported_payloads,
        "supported_response_envelopes": supported_response_envelopes,
        "enum_maps": enum_maps,
        "field_rules": field_rules,
    }

    return {
        "contract": contract,
        "blockers": [],
        "summary_stats": {
            "total_supported_payload_types": len(supported_payloads),
        },
    }
