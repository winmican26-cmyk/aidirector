"""
API Facade Spec — Batch 112

Unified specification for the API facade including routes, envelope schema,
status codes, request types, and handler notes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import PipelineConfig


def build_api_facade_spec(
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build full facade spec."""
    if config is None:
        config = PipelineConfig()
    if not config.api_facade_spec_enabled:
        return {
            "spec": None,
            "blockers": [{"reason": "api_facade_spec_disabled"}],
            "summary_stats": {},
        }

    from .api_facade_routes import build_api_route_registry
    from .api_facade_handlers import (
        handle_get_health,
        handle_get_dashboard,
        handle_post_review_actions,
    )

    routes = build_api_route_registry(config=config)

    # Response envelope schema notes.
    response_envelope_schema = {
        "always_includes": ["http_status", "ok", "method", "path", "response_type", "contract_version", "message"],
        "conditional": {
            "data": "present on success (200), null on error",
            "errors": "list of {field, message} on validation_error (400)",
            "blockers": "list of {reason} on blocked (403) or internal error (500)",
        },
    }

    # Status code map.
    status_code_map = {
        "200": "success or preview-only accepted",
        "400": "validation_error - malformed or missing required fields",
        "403": "blocked - feature disabled or permission denied",
        "404": "not_found - route or resource missing",
        "500": "internal error - artifact missing or malformed (rare)",
    }

    # Request type map from routes.
    request_type_map = {}
    for r in routes.get("routes", []):
        if r.get("request_type"):
            request_type_map[f"{r['method']} {r['path']}"] = r["request_type"]

    # Handler notes.
    handler_notes = {}
    if config.api_facade_include_handler_notes_in_spec:
        handler_notes = {
            "read_handlers": "Read from latest artifact summaries. Return 200 with data payload. Return safe empty structure if artifact missing.",
            "write_handlers": "Validate payload using Batch 111 validators. Return 200 preview-only success or 400 validation error. No direct HTTP mutation engine.",
            "health_handler": "Returns service health, api version, enabled routes count, and missing artifacts list.",
        }

    spec = {
        "api_version": config.api_facade_version,
        "contract_version": config.api_facade_contract_version,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "routes": routes.get("routes", []),
        "response_envelope_schema": response_envelope_schema,
        "status_code_map": status_code_map,
        "request_type_map": request_type_map,
        "handler_notes": handler_notes,
        "artifact_backed_note": "All read routes are backed by pipeline artifacts, not a live database.",
    }

    return {
        "spec": spec,
        "blockers": [],
        "summary_stats": {"total_routes": len(spec["routes"])},
    }
