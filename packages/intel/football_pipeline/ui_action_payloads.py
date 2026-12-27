"""
UI Action Payloads — Batch 111

Builds and validates explicit payload schemas for all frontend-triggered review operations.
Provides deterministic, versioned, UI-safe request shapes with validation rules.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


# --- Supported Enums ---

SUPPORTED_REVIEW_ACTIONS = [
    "approve", "reject", "pin", "unpin", "add_note",
    "override_for_export", "undo_override",
]

SUPPORTED_ASSIGNMENT_ACTIONS = [
    "claim_for_review", "release_review_claim", "refresh_review_claim",
    "override_review_claim", "clear_expired_claim",
]

SUPPORTED_CONFIRMATION_DECISIONS = ["approved", "rejected", "deferred"]

SUPPORTED_EXECUTION_MODES = ["dry_run_only", "safe_apply", "safe_apply_with_preview"]

CONTRACT_VERSION = "1.0"


# --- Payload Builders ---

def build_review_action_submit_payload(
    candidate_key: str,
    action: str,
    reviewer_id: str | None = None,
    note: str | None = None,
    override_reason: str | None = None,
    source_screen: str | None = None,
    source_card: str | None = None,
) -> dict[str, Any]:
    """Build review action submit payload."""
    return {
        "payload_type": "review_action_submit",
        "contract_version": CONTRACT_VERSION,
        "candidate_key": candidate_key,
        "action": action,
        "reviewer_id": reviewer_id,
        "note": note,
        "override_reason": override_reason,
        "client_context": {
            "source_screen": source_screen,
            "source_card": source_card,
        },
    }


def build_assignment_action_submit_payload(
    candidate_key: str,
    action: str,
    reviewer_id: str | None = None,
    assignment_note: str | None = None,
    source_screen: str | None = None,
    source_card: str | None = None,
) -> dict[str, Any]:
    """Build assignment action submit payload."""
    return {
        "payload_type": "assignment_action_submit",
        "contract_version": CONTRACT_VERSION,
        "candidate_key": candidate_key,
        "action": action,
        "reviewer_id": reviewer_id,
        "assignment_note": assignment_note,
        "client_context": {
            "source_screen": source_screen,
            "source_card": source_card,
        },
    }


def build_execution_confirmation_submit_payload(
    console_id: str,
    decisions: list[dict[str, str]],
    confirmation_session_id: str | None = None,
    reviewer_id: str | None = None,
    source_screen: str | None = None,
    source_card: str | None = None,
) -> dict[str, Any]:
    """Build execution confirmation submit payload."""
    return {
        "payload_type": "execution_confirmation_submit",
        "contract_version": CONTRACT_VERSION,
        "console_id": console_id,
        "confirmation_session_id": confirmation_session_id,
        "reviewer_id": reviewer_id,
        "decisions": decisions,
        "client_context": {
            "source_screen": source_screen,
            "source_card": source_card,
        },
    }


def build_receipt_execution_submit_payload(
    execution_receipt_id: str,
    execution_mode: str,
    reviewer_id: str | None = None,
    source_screen: str | None = None,
    source_card: str | None = None,
) -> dict[str, Any]:
    """Build receipt execution submit payload."""
    return {
        "payload_type": "receipt_execution_submit",
        "contract_version": CONTRACT_VERSION,
        "execution_receipt_id": execution_receipt_id,
        "execution_mode": execution_mode,
        "reviewer_id": reviewer_id,
        "client_context": {
            "source_screen": source_screen,
            "source_card": source_card,
        },
    }


def build_receipt_rollback_submit_payload(
    rollback_execution_id: str,
    requested_by: str | None = None,
    reason: str | None = None,
    source_screen: str | None = None,
    source_card: str | None = None,
) -> dict[str, Any]:
    """Build receipt rollback submit payload."""
    return {
        "payload_type": "receipt_rollback_submit",
        "contract_version": CONTRACT_VERSION,
        "rollback_execution_id": rollback_execution_id,
        "requested_by": requested_by,
        "reason": reason,
        "client_context": {
            "source_screen": source_screen,
            "source_card": source_card,
        },
    }


def build_saved_filter_upsert_payload(
    reviewer_id: str,
    name: str,
    criteria: dict[str, Any],
    filter_id: str | None = None,
    is_default: bool = False,
    source_screen: str | None = None,
    source_card: str | None = None,
) -> dict[str, Any]:
    """Build saved filter upsert payload."""
    return {
        "payload_type": "saved_filter_upsert",
        "contract_version": CONTRACT_VERSION,
        "filter_id": filter_id,
        "reviewer_id": reviewer_id,
        "name": name,
        "criteria": criteria,
        "is_default": is_default,
        "client_context": {
            "source_screen": source_screen,
            "source_card": source_card,
        },
    }


def build_saved_filter_delete_payload(
    filter_id: str,
    reviewer_id: str,
    source_screen: str | None = None,
    source_card: str | None = None,
) -> dict[str, Any]:
    """Build saved filter delete payload."""
    return {
        "payload_type": "saved_filter_delete",
        "contract_version": CONTRACT_VERSION,
        "filter_id": filter_id,
        "reviewer_id": reviewer_id,
        "client_context": {
            "source_screen": source_screen,
            "source_card": source_card,
        },
    }


def build_annotation_update_payload(
    candidate_key: str,
    reviewer_id: str | None = None,
    tags_to_add: list[str] | None = None,
    tags_to_remove: list[str] | None = None,
    flags_to_set: dict[str, bool] | None = None,
    summary: str | None = None,
    source_screen: str | None = None,
    source_card: str | None = None,
) -> dict[str, Any]:
    """Build annotation update payload."""
    return {
        "payload_type": "annotation_update",
        "contract_version": CONTRACT_VERSION,
        "candidate_key": candidate_key,
        "reviewer_id": reviewer_id,
        "tags_to_add": tags_to_add or [],
        "tags_to_remove": tags_to_remove or [],
        "flags_to_set": flags_to_set or {},
        "summary": summary,
        "client_context": {
            "source_screen": source_screen,
            "source_card": source_card,
        },
    }


# --- Payload Validators ---

def validate_review_action_submit_payload(payload: dict[str, Any], config: PipelineConfig | None = None) -> list[dict[str, str]]:
    """Validate review action submit payload. Returns list of field errors."""
    if config is None:
        config = PipelineConfig()
    errors: list[dict[str, str]] = []

    if not payload.get("candidate_key"):
        errors.append({"field": "candidate_key", "message": "required"})
    if not payload.get("action"):
        errors.append({"field": "action", "message": "required"})
    elif payload["action"] not in SUPPORTED_REVIEW_ACTIONS:
        errors.append({"field": "action", "message": f"must be one of {SUPPORTED_REVIEW_ACTIONS}"})
    if config.require_reviewer_id_for_ui_write_actions and not payload.get("reviewer_id"):
        errors.append({"field": "reviewer_id", "message": "required"})
    if payload.get("action") == "override_for_export" and not payload.get("override_reason"):
        errors.append({"field": "override_reason", "message": "required when action=override_for_export"})
    if payload.get("action") == "add_note" and not payload.get("note"):
        errors.append({"field": "note", "message": "required when action=add_note"})

    return errors


def validate_assignment_action_submit_payload(payload: dict[str, Any], config: PipelineConfig | None = None) -> list[dict[str, str]]:
    """Validate assignment action submit payload."""
    if config is None:
        config = PipelineConfig()
    errors: list[dict[str, str]] = []

    if not payload.get("candidate_key"):
        errors.append({"field": "candidate_key", "message": "required"})
    if not payload.get("action"):
        errors.append({"field": "action", "message": "required"})
    elif payload["action"] not in SUPPORTED_ASSIGNMENT_ACTIONS:
        errors.append({"field": "action", "message": f"must be one of {SUPPORTED_ASSIGNMENT_ACTIONS}"})
    if config.require_reviewer_id_for_ui_write_actions and not payload.get("reviewer_id"):
        errors.append({"field": "reviewer_id", "message": "required"})

    return errors


def validate_execution_confirmation_submit_payload(payload: dict[str, Any], config: PipelineConfig | None = None) -> list[dict[str, str]]:
    """Validate execution confirmation submit payload."""
    if config is None:
        config = PipelineConfig()
    errors: list[dict[str, str]] = []

    if not payload.get("console_id"):
        errors.append({"field": "console_id", "message": "required"})
    decisions = payload.get("decisions", [])
    if not isinstance(decisions, list) or len(decisions) == 0:
        errors.append({"field": "decisions", "message": "must contain at least one planned action decision"})
    elif len(decisions) > config.max_ui_confirmation_decisions:
        errors.append({"field": "decisions", "message": f"max {config.max_ui_confirmation_decisions} decisions allowed"})
    else:
        for i, d in enumerate(decisions):
            if not d.get("planned_action_id"):
                errors.append({"field": f"decisions[{i}].planned_action_id", "message": "required"})
            if not d.get("decision"):
                errors.append({"field": f"decisions[{i}].decision", "message": "required"})
            elif d["decision"] not in SUPPORTED_CONFIRMATION_DECISIONS:
                errors.append({"field": f"decisions[{i}].decision", "message": f"must be one of {SUPPORTED_CONFIRMATION_DECISIONS}"})

    return errors


def validate_receipt_execution_submit_payload(payload: dict[str, Any], config: PipelineConfig | None = None) -> list[dict[str, str]]:
    """Validate receipt execution submit payload."""
    errors: list[dict[str, str]] = []

    if not payload.get("execution_receipt_id"):
        errors.append({"field": "execution_receipt_id", "message": "required"})
    if not payload.get("execution_mode"):
        errors.append({"field": "execution_mode", "message": "required"})
    elif payload["execution_mode"] not in SUPPORTED_EXECUTION_MODES:
        errors.append({"field": "execution_mode", "message": f"must be one of {SUPPORTED_EXECUTION_MODES}"})

    return errors


def validate_receipt_rollback_submit_payload(payload: dict[str, Any], config: PipelineConfig | None = None) -> list[dict[str, str]]:
    """Validate receipt rollback submit payload."""
    errors: list[dict[str, str]] = []

    if not payload.get("rollback_execution_id"):
        errors.append({"field": "rollback_execution_id", "message": "required"})

    return errors


def validate_saved_filter_upsert_payload(payload: dict[str, Any], config: PipelineConfig | None = None) -> list[dict[str, str]]:
    """Validate saved filter upsert payload."""
    if config is None:
        config = PipelineConfig()
    errors: list[dict[str, str]] = []

    if not payload.get("reviewer_id"):
        errors.append({"field": "reviewer_id", "message": "required"})
    if not payload.get("name"):
        errors.append({"field": "name", "message": "required"})
    if not isinstance(payload.get("criteria"), dict):
        errors.append({"field": "criteria", "message": "must be a dict"})
    ctx = payload.get("client_context", {})
    if isinstance(ctx, dict) and len(ctx) > config.max_ui_client_context_fields:
        errors.append({"field": "client_context", "message": f"max {config.max_ui_client_context_fields} fields"})

    return errors


def validate_saved_filter_delete_payload(payload: dict[str, Any], config: PipelineConfig | None = None) -> list[dict[str, str]]:
    """Validate saved filter delete payload."""
    errors: list[dict[str, str]] = []

    if not payload.get("filter_id"):
        errors.append({"field": "filter_id", "message": "required"})
    if not payload.get("reviewer_id"):
        errors.append({"field": "reviewer_id", "message": "required"})

    return errors


def validate_annotation_update_payload(payload: dict[str, Any], config: PipelineConfig | None = None) -> list[dict[str, str]]:
    """Validate annotation update payload."""
    if config is None:
        config = PipelineConfig()
    errors: list[dict[str, str]] = []

    if not payload.get("candidate_key"):
        errors.append({"field": "candidate_key", "message": "required"})
    tags_add = payload.get("tags_to_add", [])
    tags_remove = payload.get("tags_to_remove", [])
    total_tags = len(tags_add) + len(tags_remove)
    if total_tags > config.max_ui_annotation_tags_per_update:
        errors.append({"field": "tags_to_add/tags_to_remove", "message": f"max {config.max_ui_annotation_tags_per_update} tags total"})
    summary = payload.get("summary")
    if summary is not None and len(str(summary)) > config.max_annotation_summary_length:
        errors.append({"field": "summary", "message": f"max length {config.max_annotation_summary_length}"})

    return errors
