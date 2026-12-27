"""
API Facade Responses — Batch 112

Normalized HTTP-like response envelopes for all API facade operations.
Consistent shape: success, error, validation_error, not_found, blocked.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import PipelineConfig

CONTRACT_VERSION = "1.0"


def _meta(handler_name: str | None = None) -> dict[str, Any]:
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "handler_name": handler_name,
    }


def build_api_success_response(
    data: dict[str, Any] | None = None,
    message: str = "Success",
    method: str = "GET",
    path: str = "/",
    handler_name: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build 200 success response."""
    return {
        "http_status": 200,
        "ok": True,
        "method": method,
        "path": path,
        "response_type": "success",
        "contract_version": CONTRACT_VERSION,
        "message": message,
        "data": data,
        "errors": [],
        "blockers": [],
        "meta": _meta(handler_name),
    }


def build_api_error_response(
    message: str = "Internal error",
    method: str = "GET",
    path: str = "/",
    handler_name: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build 500 error response."""
    return {
        "http_status": 500,
        "ok": False,
        "method": method,
        "path": path,
        "response_type": "error",
        "contract_version": CONTRACT_VERSION,
        "message": message,
        "data": None,
        "errors": [],
        "blockers": [],
        "meta": _meta(handler_name),
    }


def build_api_validation_error_response(
    field_errors: list[dict[str, str]],
    message: str = "Validation failed",
    method: str = "POST",
    path: str = "/",
    handler_name: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build 400 validation error response."""
    return {
        "http_status": 400,
        "ok": False,
        "method": method,
        "path": path,
        "response_type": "validation_error",
        "contract_version": CONTRACT_VERSION,
        "message": message,
        "data": None,
        "errors": field_errors,
        "blockers": [],
        "meta": _meta(handler_name),
    }


def build_api_not_found_response(
    message: str = "Resource not found",
    method: str = "GET",
    path: str = "/",
    handler_name: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build 404 not found response."""
    return {
        "http_status": 404,
        "ok": False,
        "method": method,
        "path": path,
        "response_type": "not_found",
        "contract_version": CONTRACT_VERSION,
        "message": message,
        "data": None,
        "errors": [],
        "blockers": [],
        "meta": _meta(handler_name),
    }


def build_api_blocked_response(
    message: str = "Feature disabled or blocked",
    method: str = "POST",
    path: str = "/",
    handler_name: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build 403 blocked/disabled response."""
    return {
        "http_status": 403,
        "ok": False,
        "method": method,
        "path": path,
        "response_type": "blocked",
        "contract_version": CONTRACT_VERSION,
        "message": message,
        "data": None,
        "errors": [],
        "blockers": [{"reason": message}],
        "meta": _meta(handler_name),
    }


def build_api_preview_success_response(
    result_summary: dict[str, Any] | None = None,
    message: str = "Accepted for preview only",
    method: str = "POST",
    path: str = "/",
    handler_name: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build 200 success response for preview-only write handlers."""
    return {
        "http_status": 200,
        "ok": True,
        "method": method,
        "path": path,
        "response_type": "success",
        "contract_version": CONTRACT_VERSION,
        "message": message,
        "data": {"status": "accepted_preview_only", "result_summary": result_summary},
        "errors": [],
        "blockers": [],
        "meta": _meta(handler_name),
    }
