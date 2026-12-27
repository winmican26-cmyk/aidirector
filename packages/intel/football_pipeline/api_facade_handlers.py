"""
API Facade Handlers — Batch 112

Artifact-backed and contract-backed handlers for all API facade routes.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig
from .api_facade_responses import (
    build_api_success_response,
    build_api_error_response,
    build_api_validation_error_response,
    build_api_not_found_response,
    build_api_blocked_response,
    build_api_preview_success_response,
)


def _safe_read_artifact(artifact_summary: dict[str, Any] | None, config: PipelineConfig) -> dict[str, Any]:
    """Safely read artifact or return safe empty structure."""
    if artifact_summary and not artifact_summary.get("blockers"):
        return artifact_summary
    if config.api_facade_return_safe_empty_reads_when_missing:
        return {}
    return {}


def handle_get_health(
    *,
    route_registry: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/health."""
    if config is None:
        config = PipelineConfig()
    return build_api_success_response(
        data={
            "service": "football_pipeline_api_facade",
            "api_version": config.api_facade_version,
            "status": "ok",
            "enabled_routes": route_registry.get("summary_stats", {}).get("total_routes", 0),
            "artifact_backed": True,
            "missing_optional_artifacts": [],
        },
        message="Service healthy",
        method="GET",
        path="/api/v1/health",
        handler_name="handle_get_health",
        config=config,
    )


def handle_get_routes(
    *,
    route_registry: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/routes."""
    if config is None:
        config = PipelineConfig()
    return build_api_success_response(
        data=route_registry,
        message="Route registry",
        method="GET",
        path="/api/v1/routes",
        handler_name="handle_get_routes",
        config=config,
    )


def handle_get_dashboard(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/dashboard."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="Dashboard summary",
        method="GET",
        path="/api/v1/dashboard",
        handler_name="handle_get_dashboard",
        config=config,
    )


def handle_get_review_queue(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/review-queue."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="Review queue",
        method="GET",
        path="/api/v1/review-queue",
        handler_name="handle_get_review_queue",
        config=config,
    )


def handle_get_reviewer_inbox(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/reviewer-inbox."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="Reviewer inbox",
        method="GET",
        path="/api/v1/reviewer-inbox",
        handler_name="handle_get_reviewer_inbox",
        config=config,
    )


def handle_get_reel_detail_index(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/reel-detail-index."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="Reel detail index",
        method="GET",
        path="/api/v1/reel-detail-index",
        handler_name="handle_get_reel_detail_index",
        config=config,
    )


def handle_get_execution_console(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/execution-console."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="Execution console",
        method="GET",
        path="/api/v1/execution-console",
        handler_name="handle_get_execution_console",
        config=config,
    )


def handle_get_session_plans(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/session-plans."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="Session plans",
        method="GET",
        path="/api/v1/session-plans",
        handler_name="handle_get_session_plans",
        config=config,
    )


def handle_get_audit_timeline(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/audit-timeline."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="Audit timeline",
        method="GET",
        path="/api/v1/audit-timeline",
        handler_name="handle_get_audit_timeline",
        config=config,
    )


def handle_get_ui_contract(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/ui-contract."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="UI binding contract",
        method="GET",
        path="/api/v1/ui-contract",
        handler_name="handle_get_ui_contract",
        config=config,
    )


def handle_get_ui_action_contract(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/ui-action-contract."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="UI action contract",
        method="GET",
        path="/api/v1/ui-action-contract",
        handler_name="handle_get_ui_action_contract",
        config=config,
    )


def handle_get_operator_summary(
    *,
    artifact_summary: dict[str, Any] | None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/operator-summary."""
    if config is None:
        config = PipelineConfig()
    data = _safe_read_artifact(artifact_summary, config)
    return build_api_success_response(
        data=data,
        message="Operator summary",
        method="GET",
        path="/api/v1/operator-summary",
        handler_name="handle_get_operator_summary",
        config=config,
    )


# --- Write handlers ---

def handle_post_review_actions(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/review-actions."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/review-actions", config=config)

    # Validate payload using Batch 111 validator.
    from .ui_action_payloads import validate_review_action_submit_payload
    errors = validate_review_action_submit_payload(payload, config)
    if errors:
        return build_api_validation_error_response(field_errors=errors, method="POST", path="/api/v1/review-actions", handler_name="handle_post_review_actions", config=config)

    if config.api_facade_allow_preview_only_write_handlers:
        return build_api_preview_success_response(
            result_summary={"candidate_key": payload.get("candidate_key"), "action": payload.get("action")},
            message="Review action payload validated and accepted for preview.",
            method="POST",
            path="/api/v1/review-actions",
            handler_name="handle_post_review_actions",
            config=config,
        )

    return build_api_success_response(message="Review action accepted", method="POST", path="/api/v1/review-actions", handler_name="handle_post_review_actions", config=config)


def handle_post_assignment_actions(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/assignment-actions."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/assignment-actions", config=config)

    from .ui_action_payloads import validate_assignment_action_submit_payload
    errors = validate_assignment_action_submit_payload(payload, config)
    if errors:
        return build_api_validation_error_response(field_errors=errors, method="POST", path="/api/v1/assignment-actions", handler_name="handle_post_assignment_actions", config=config)

    return build_api_preview_success_response(
        result_summary={"candidate_key": payload.get("candidate_key"), "action": payload.get("action")},
        message="Assignment action validated and accepted.",
        method="POST", path="/api/v1/assignment-actions", handler_name="handle_post_assignment_actions", config=config,
    )


def handle_post_execution_confirmations(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/execution-confirmations."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/execution-confirmations", config=config)

    from .ui_action_payloads import validate_execution_confirmation_submit_payload
    errors = validate_execution_confirmation_submit_payload(payload, config)
    if errors:
        return build_api_validation_error_response(field_errors=errors, method="POST", path="/api/v1/execution-confirmations", handler_name="handle_post_execution_confirmations", config=config)

    return build_api_preview_success_response(
        result_summary={"console_id": payload.get("console_id"), "decisions_count": len(payload.get("decisions", []))},
        message="Execution confirmations validated.",
        method="POST", path="/api/v1/execution-confirmations", handler_name="handle_post_execution_confirmations", config=config,
    )


def handle_post_receipt_executions(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/receipt-executions."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/receipt-executions", config=config)

    from .ui_action_payloads import validate_receipt_execution_submit_payload
    errors = validate_receipt_execution_submit_payload(payload)
    if errors:
        return build_api_validation_error_response(field_errors=errors, method="POST", path="/api/v1/receipt-executions", handler_name="handle_post_receipt_executions", config=config)

    return build_api_preview_success_response(
        result_summary={"execution_receipt_id": payload.get("execution_receipt_id"), "mode": payload.get("execution_mode")},
        message="Receipt execution accepted.",
        method="POST", path="/api/v1/receipt-executions", handler_name="handle_post_receipt_executions", config=config,
    )


def handle_post_receipt_rollbacks(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/receipt-rollbacks."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/receipt-rollbacks", config=config)

    from .ui_action_payloads import validate_receipt_rollback_submit_payload
    errors = validate_receipt_rollback_submit_payload(payload)
    if errors:
        return build_api_validation_error_response(field_errors=errors, method="POST", path="/api/v1/receipt-rollbacks", handler_name="handle_post_receipt_rollbacks", config=config)

    return build_api_preview_success_response(
        result_summary={"rollback_execution_id": payload.get("rollback_execution_id")},
        message="Rollback request accepted.",
        method="POST", path="/api/v1/receipt-rollbacks", handler_name="handle_post_receipt_rollbacks", config=config,
    )


def handle_post_saved_filters(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/saved-filters."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/saved-filters", config=config)

    from .ui_action_payloads import validate_saved_filter_upsert_payload
    errors = validate_saved_filter_upsert_payload(payload, config)
    if errors:
        return build_api_validation_error_response(field_errors=errors, method="POST", path="/api/v1/saved-filters", handler_name="handle_post_saved_filters", config=config)

    return build_api_preview_success_response(
        result_summary={"filter_id": payload.get("filter_id"), "name": payload.get("name")},
        message="Saved filter upserted.",
        method="POST", path="/api/v1/saved-filters", handler_name="handle_post_saved_filters", config=config,
    )


def handle_delete_saved_filters(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle DELETE /api/v1/saved-filters."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="DELETE", path="/api/v1/saved-filters", config=config)

    from .ui_action_payloads import validate_saved_filter_delete_payload
    errors = validate_saved_filter_delete_payload(payload, config)
    if errors:
        return build_api_validation_error_response(field_errors=errors, method="DELETE", path="/api/v1/saved-filters", handler_name="handle_delete_saved_filters", config=config)

    return build_api_preview_success_response(
        result_summary={"filter_id": payload.get("filter_id")},
        message="Saved filter deleted.",
        method="DELETE", path="/api/v1/saved-filters", handler_name="handle_delete_saved_filters", config=config,
    )


def handle_post_annotations(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/annotations."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/annotations", config=config)

    from .ui_action_payloads import validate_annotation_update_payload
    errors = validate_annotation_update_payload(payload, config)
    if errors:
        return build_api_validation_error_response(field_errors=errors, method="POST", path="/api/v1/annotations", handler_name="handle_post_annotations", config=config)

    return build_api_preview_success_response(
        result_summary={"candidate_key": payload.get("candidate_key"), "tags_count": len(payload.get("tags_to_add", []))},
        message="Annotation update accepted.",
        method="POST", path="/api/v1/annotations", handler_name="handle_post_annotations", config=config,
    )


# ============================================================================
# RG-Q2: Query Action Bridge Handlers
# ============================================================================


def handle_post_query_clips(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
    job_artifacts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/query-clips — RG-Q2 clip query with intent."""
    if config is None:
        config = PipelineConfig()
    if job_artifacts is None:
        job_artifacts = {}
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/query-clips", config=config)

    from .query_action_bridge import handle_post_query_clips as query_handler

    return query_handler(
        request_payload=payload,
        job_artifacts=job_artifacts,
        config=config,
    )


def handle_post_generate_long_form(
    *,
    payload: dict[str, Any],
    config: PipelineConfig | None = None,
    job_artifacts: dict[str, Any] | None = None,
    job_dir: Any | None = None,
    orchestrator: Any | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/generate-long-form — RG-Q2 long-form trigger."""
    if config is None:
        config = PipelineConfig()
    if job_artifacts is None:
        job_artifacts = {}
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/generate-long-form", config=config)

    from .query_action_bridge import handle_post_generate_long_form as long_form_handler

    return long_form_handler(
        request_payload=payload,
        job_artifacts=job_artifacts,
        job_dir=job_dir,
        config=config,
        orchestrator=orchestrator,
    )


def handle_get_all_clips(
    *,
    config: PipelineConfig | None = None,
    job_artifacts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Handle GET /api/v1/all-clips — RG-Q2 list all indexed clips."""
    if config is None:
        config = PipelineConfig()
    if job_artifacts is None:
        job_artifacts = {}
    if not config.api_facade_handlers_enabled:
        return build_api_blocked_response(message="API facade handlers disabled", method="GET", path="/api/v1/all-clips", config=config)

    from .query_action_bridge import handle_get_all_clips as all_clips_handler

    return all_clips_handler(
        job_artifacts=job_artifacts,
        config=config,
    )
