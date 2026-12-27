"""
UI Action Responses — Batch 111

Normalized response envelopes for all UI write actions.
Consistent shape: success, error, validation_error, preview.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import PipelineConfig

SUPPORTED_RESPONSE_TYPES = ["success", "error", "validation_error", "preview"]
CONTRACT_VERSION = "1.0"


def build_ui_action_success_response(
    action_type: str,
    message: str,
    payload_echo: dict[str, Any] | None = None,
    result_summary: dict[str, Any] | None = None,
    next_recommended_step: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build success response envelope."""
    if config is None:
        config = PipelineConfig()
    return {
        "response_type": "success",
        "contract_version": CONTRACT_VERSION,
        "action_type": action_type,
        "status": "success",
        "message": message,
        "payload_echo": payload_echo if config.include_payload_echo_in_ui_action_responses else None,
        "result_summary": result_summary,
        "field_errors": [],
        "blockers": [],
        "next_recommended_step": next_recommended_step,
    }


def build_ui_action_error_response(
    action_type: str,
    message: str,
    blockers: list[dict[str, Any]] | None = None,
    payload_echo: dict[str, Any] | None = None,
    next_recommended_step: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build error response envelope."""
    if config is None:
        config = PipelineConfig()
    return {
        "response_type": "error",
        "contract_version": CONTRACT_VERSION,
        "action_type": action_type,
        "status": "error",
        "message": message,
        "payload_echo": payload_echo if config.include_payload_echo_in_ui_action_responses else None,
        "result_summary": None,
        "field_errors": [],
        "blockers": blockers or [],
        "next_recommended_step": next_recommended_step,
    }


def build_ui_action_validation_response(
    action_type: str,
    field_errors: list[dict[str, str]],
    payload_echo: dict[str, Any] | None = None,
    next_recommended_step: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build validation error response envelope."""
    if config is None:
        config = PipelineConfig()
    return {
        "response_type": "validation_error",
        "contract_version": CONTRACT_VERSION,
        "action_type": action_type,
        "status": "validation_error",
        "message": "Payload validation failed.",
        "payload_echo": payload_echo if config.include_payload_echo_in_ui_action_responses else None,
        "result_summary": None,
        "field_errors": [{"field": e.get("field", ""), "message": e.get("message", "")} for e in field_errors],
        "blockers": [],
        "next_recommended_step": next_recommended_step,
    }


def build_ui_action_preview_response(
    action_type: str,
    message: str,
    result_summary: dict[str, Any] | None = None,
    payload_echo: dict[str, Any] | None = None,
    next_recommended_step: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build preview response envelope (dry-run result)."""
    if config is None:
        config = PipelineConfig()
    return {
        "response_type": "preview",
        "contract_version": CONTRACT_VERSION,
        "action_type": action_type,
        "status": "preview",
        "message": message,
        "payload_echo": payload_echo if config.include_payload_echo_in_ui_action_responses else None,
        "result_summary": result_summary,
        "field_errors": [],
        "blockers": [],
        "next_recommended_step": next_recommended_step,
    }
