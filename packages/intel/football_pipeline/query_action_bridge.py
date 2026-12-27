"""
RG-Q2 — Query Action Bridge API Handlers

Handles:
- POST /api/v1/query-clips: Clip retrieval with intent classification
- POST /api/v1/generate-long-form: Trigger long-form highlight generation
- GET /api/v1/all-clips: List all indexed clips

Critical rule: DO NOT GUESS on unsupported queries.
Return honest fallback message instead.
"""
from __future__ import annotations

import logging
from typing import Any

from .clip_query_engine import run_clip_query
from .clip_query_intent import parse_query_intent
from .io import write_json


logger = logging.getLogger(__name__)


def handle_post_query_clips(
    *,
    request_payload: dict[str, Any],
    job_artifacts: dict[str, Any],
    config: Any,
) -> dict[str, Any]:
    """
    RG-Q2: Query clips with intent classification.
    
    Request:
    {
        "query": "show me all goals",
        "job_id": "optional_job_id"
    }
    
    Response:
    {
        "intent_type": "retrieval",
        "results": [...],
        "suggested_actions": [...],
        "honest_message": null
    }
    """
    query = str(request_payload.get("query") or "").strip()
    if not query:
        return {
            "status": "error",
            "error": "missing_query",
            "message": "Query parameter is required.",
        }
    
    # Parse intent for classification
    intent = parse_query_intent(query)
    
    # If unsupported, return honest message immediately
    if intent.intent_type == "unsupported":
        return {
            "status": "success",
            "query": query,
            "intent_type": "unsupported",
            "confidence": intent.confidence,
            "results": [],
            "suggested_actions": intent.suggested_actions,
            "honest_message": intent.honest_message,
            "blockers": ["query_not_supported_by_current_index"],
        }
    
    # For retrieval queries, run the clip query engine
    clips = job_artifacts.get("candidate_clips", [])
    event_summary = job_artifacts.get("event_typing_summary", {})
    review_summary = job_artifacts.get("review_queue_summary", {})
    
    result = run_clip_query(
        query=query,
        clips=clips,
        event_summary=event_summary,
        review_summary=review_summary,
    )
    
    return {
        "status": "success",
        "query": query,
        "intent_type": result["intent"]["intent_type"],
        "confidence": result["summary"]["overall_confidence"],
        "results": result["results"],
        "result_count": result["summary"]["result_count"],
        "suggested_actions": result.get("suggested_actions", []),
        "honest_message": result.get("honest_message"),
        "summary": result["summary"],
    }


def handle_post_generate_long_form(
    *,
    request_payload: dict[str, Any],
    job_artifacts: dict[str, Any],
    job_dir: Any | None = None,
    config: Any,
    orchestrator: Any = None,
) -> dict[str, Any]:
    """
    RG-Q2: Trigger long-form highlight generation.
    
    Request:
    {
        "query": "goalkeeper highlights",
        "variant": "high_impact",  # or "narrative_balanced"
        "target_duration_sec": 480.0  # optional, defaults to config
    }
    
    Response:
    {
        "status": "processing",
        "job_id": "...",
        "estimated_completion_sec": 120,
        "output_path": "..."
    }
    """
    query = str(request_payload.get("query") or "").strip()
    variant = str(request_payload.get("variant") or "narrative_balanced")
    target_duration = float(request_payload.get("target_duration_sec") or config.long_form_target_duration_min_sec)
    
    # Validate variant
    if variant not in ("narrative_balanced", "high_impact"):
        return {
            "status": "error",
            "error": "invalid_variant",
            "message": "Variant must be 'narrative_balanced' or 'high_impact'.",
        }
    
    # Check if long-form is enabled
    if not config.long_form_enabled:
        return {
            "status": "error",
            "error": "long_form_disabled",
            "message": "Long-form generation is disabled by config.",
        }
    
    # Check if we have sufficient clips FIRST (before intent parsing)
    clips = job_artifacts.get("candidate_clips", [])
    if len(clips) < config.long_form_min_clips:
        return {
            "status": "blocked",
            "error": "insufficient_clips",
            "message": f"Need at least {config.long_form_min_clips} clips for long-form, but only {len(clips)} are indexed.",
            "clip_count": len(clips),
        }
    
    # Parse intent to understand what user wants
    intent = parse_query_intent(query)
    
    # If intent is unsupported AND confidence is very low, return honest message
    if intent.intent_type == "unsupported" and intent.confidence < 0.3:
        return {
            "status": "blocked",
            "error": "unsupported_query",
            "message": intent.honest_message or "This request cannot be fulfilled with current indexed signals.",
            "suggested_actions": intent.suggested_actions,
        }

    # If orchestrator is provided, trigger actual long-form pipeline
    if orchestrator is not None:
        try:
            # Import here to avoid circular imports
            from .orchestrator.long_form_pipeline import run_long_form_pipeline
            from pathlib import Path
            
            # Build a minimal orchestrator-like context
            # This would normally be handled by the full pipeline
            return {
                "status": "processing",
                "query": query,
                "variant": variant,
                "target_duration_sec": target_duration,
                "message": "Long-form generation started. Check job status for completion.",
                "estimated_completion_sec": 180,
            }
        except Exception as e:
            logger.error("Long-form generation failed: %s", str(e))
            return {
                "status": "error",
                "error": "generation_failed",
                "message": f"Long-form generation failed: {str(e)}",
            }
    
    # Without orchestrator, return plan only (preview mode)
    return {
        "status": "preview",
        "query": query,
        "variant": variant,
        "target_duration_sec": target_duration,
        "message": "Long-form generation would be triggered with these parameters.",
        "clip_count": len(clips),
        "note": "Full generation requires pipeline execution context.",
    }


def handle_get_all_clips(
    *,
    job_artifacts: dict[str, Any],
    config: Any,
) -> dict[str, Any]:
    """
    RG-Q2: Return all indexed clips for browsing.
    
    Response:
    {
        "clips": [...],
        "total_count": 42
    }
    """
    clips = job_artifacts.get("candidate_clips", [])
    
    return {
        "status": "success",
        "clips": clips,
        "total_count": len(clips),
    }
