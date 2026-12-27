"""
API Facade Routes — Batch 112

Deterministic route registry mapping methods/paths to handler names and metadata.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_api_route_registry(
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build explicit route registry."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_routes_enabled:
        return {
            "routes": [],
            "blockers": [{"reason": "api_facade_routes_disabled"}],
            "summary_stats": {"total_routes": 0},
        }

    # Define all supported routes.
    raw_routes = [
        # Read endpoints
        {"method": "GET", "path": "/api/v1/dashboard", "handler": "handle_get_dashboard", "request_type": None, "response_type": "dashboard", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/review-queue", "handler": "handle_get_review_queue", "request_type": None, "response_type": "review_queue", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/reviewer-inbox", "handler": "handle_get_reviewer_inbox", "request_type": None, "response_type": "reviewer_inbox", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/reel-detail-index", "handler": "handle_get_reel_detail_index", "request_type": None, "response_type": "reel_detail_index", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/execution-console", "handler": "handle_get_execution_console", "request_type": None, "response_type": "execution_console", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/session-plans", "handler": "handle_get_session_plans", "request_type": None, "response_type": "session_plans", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/audit-timeline", "handler": "handle_get_audit_timeline", "request_type": None, "response_type": "audit_timeline", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/ui-contract", "handler": "handle_get_ui_contract", "request_type": None, "response_type": "ui_contract", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/ui-action-contract", "handler": "handle_get_ui_action_contract", "request_type": None, "response_type": "ui_action_contract", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/operator-summary", "handler": "handle_get_operator_summary", "request_type": None, "response_type": "operator_summary", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/health", "handler": "handle_get_health", "request_type": None, "response_type": "health", "artifact_backed": False},
        {"method": "GET", "path": "/api/v1/routes", "handler": "handle_get_routes", "request_type": None, "response_type": "routes", "artifact_backed": False},
        # Write endpoints
        {"method": "POST", "path": "/api/v1/review-actions", "handler": "handle_post_review_actions", "request_type": "review_action_submit", "response_type": "review_action_result", "artifact_backed": False},
        {"method": "POST", "path": "/api/v1/assignment-actions", "handler": "handle_post_assignment_actions", "request_type": "assignment_action_submit", "response_type": "assignment_action_result", "artifact_backed": False},
        {"method": "POST", "path": "/api/v1/execution-confirmations", "handler": "handle_post_execution_confirmations", "request_type": "execution_confirmation_submit", "response_type": "execution_confirmation_result", "artifact_backed": False},
        {"method": "POST", "path": "/api/v1/receipt-executions", "handler": "handle_post_receipt_executions", "request_type": "receipt_execution_submit", "response_type": "receipt_execution_result", "artifact_backed": False},
        {"method": "POST", "path": "/api/v1/receipt-rollbacks", "handler": "handle_post_receipt_rollbacks", "request_type": "receipt_rollback_submit", "response_type": "receipt_rollback_result", "artifact_backed": False},
        {"method": "POST", "path": "/api/v1/saved-filters", "handler": "handle_post_saved_filters", "request_type": "saved_filter_upsert", "response_type": "saved_filter_result", "artifact_backed": False},
        {"method": "DELETE", "path": "/api/v1/saved-filters", "handler": "handle_delete_saved_filters", "request_type": "saved_filter_delete", "response_type": "saved_filter_result", "artifact_backed": False},
        {"method": "POST", "path": "/api/v1/annotations", "handler": "handle_post_annotations", "request_type": "annotation_update", "response_type": "annotation_result", "artifact_backed": False},
        # RG-Q2: Query action bridge endpoints
        {"method": "POST", "path": "/api/v1/query-clips", "handler": "handle_post_query_clips", "request_type": "clip_query", "response_type": "query_result", "artifact_backed": True},
        {"method": "POST", "path": "/api/v1/generate-long-form", "handler": "handle_post_generate_long_form", "request_type": "long_form_request", "response_type": "long_form_result", "artifact_backed": True},
        {"method": "GET", "path": "/api/v1/all-clips", "handler": "handle_get_all_clips", "request_type": None, "response_type": "clip_list", "artifact_backed": True},
    ]

    routes = []
    for i, r in enumerate(raw_routes):
        routes.append({
            "route_id": f"route_{r['method'].lower()}_{r['path'].replace('/', '_').strip('_')}",
            "method": r["method"],
            "path": r["path"],
            "handler_name": r["handler"],
            "request_type": r["request_type"],
            "response_type": r["response_type"],
            "artifact_backed": r["artifact_backed"],
            "enabled": True,
        })

    # Deterministic ordering by method, path, route_id.
    routes.sort(key=lambda r: (r["method"], r["path"], r["route_id"]))

    # Cap routes.
    if config.max_api_routes > 0:
        routes = routes[:config.max_api_routes]

    return {
        "routes": routes,
        "blockers": [],
        "summary_stats": {"total_routes": len(routes)},
    }


def resolve_api_route(
    method: str,
    path: str,
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Resolve a route by method and path."""
    registry = build_api_route_registry(config=config)
    for r in registry["routes"]:
        if r["method"] == method and r["path"] == path:
            return r
    return {}
