"""
Distribution History - Batch RG-10

Tracks distribution planning and execution state over time.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def append_distribution_history_entries(
    distribution_entries: list[dict[str, Any]],
    *,
    existing_history: list[dict[str, Any]] | None = None,
    publishing_history: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Append structured distribution-history records for RG-10 entries."""
    if config is None:
        config = PipelineConfig()

    if not config.distribution_history_enabled:
        return {
            "distribution_history_version": config.distribution_manifest_version,
            "distribution_history_entries": list(existing_history or []),
            "summary_stats": {},
            "blockers": [{"reason": "distribution_history_disabled"}],
            "honest_limits": "Distribution history is disabled.",
        }

    history = list(existing_history or [])
    publish_entries = list((publishing_history or {}).get("publishing_history_entries", []))

    for entry in distribution_entries:
        targets = list(entry.get("recommended_platform_targets") or config.distribution_platform_target_defaults or [])
        if not targets:
            targets = ["youtube_shorts"]
        for platform_target in targets:
            matched_publish = _find_matching_publish_record(entry, platform_target, publish_entries)
            history.append({
                "distribution_entry_id": str(entry.get("distribution_entry_id") or ""),
                "candidate_key": str(entry.get("candidate_key") or ""),
                "delivery_bundle_id": str(entry.get("delivery_bundle_id") or ""),
                "selected_title_variant": str(entry.get("selected_title_variant") or ""),
                "platform_target": platform_target,
                "distribution_status": str(entry.get("distribution_status") or "blocked_from_distribution"),
                "scheduled_time": entry.get("scheduled_time"),
                "executed_time": matched_publish.get("upload_finished_at") if matched_publish else None,
                "history_reason": str(entry.get("distribution_rationale") or ""),
                "result_summary": {
                    "recommended_publish_slot": entry.get("recommended_publish_slot"),
                    "distribution_warnings": list(entry.get("distribution_warnings", [])),
                    "distribution_blockers": list(entry.get("distribution_blockers", [])),
                    "publish_upload_status": matched_publish.get("upload_status") if matched_publish else None,
                },
            })

    return {
        "distribution_history_version": config.distribution_manifest_version,
        "distribution_history_entries": history,
        "summary_stats": {
            "total_entries": len(history),
            "already_distributed_count": sum(
                1 for item in history if item.get("distribution_status") == "already_distributed"
            ),
            "held_entry_count": sum(
                1
                for item in history
                if item.get("distribution_status") in {"held_for_rotation", "held_for_quality"}
            ),
            "blocked_entry_count": sum(
                1 for item in history if item.get("distribution_status") == "blocked_from_distribution"
            ),
            "executed_entry_count": sum(1 for item in history if item.get("executed_time")),
        },
        "blockers": [],
        "honest_limits": (
            "This is not guaranteed growth optimization. "
            "This is not full multi-platform automation. "
            "It tracks planned and executed distribution states to reduce repost chaos."
        ),
    }


def get_distribution_history_for_candidate(
    history_summary: dict[str, Any],
    candidate_key: str,
) -> list[dict[str, Any]]:
    """Return all distribution-history records for a candidate."""
    entries = list(history_summary.get("distribution_history_entries", []))
    return [item for item in entries if str(item.get("candidate_key") or "") == str(candidate_key or "")]


def compute_distribution_repeat_risk(
    history_summary: dict[str, Any],
    *,
    candidate_key: str | None = None,
    lookback_window: int | None = None,
) -> float:
    """Estimate repeat risk from recent history density."""
    entries = list(history_summary.get("distribution_history_entries", []))
    if candidate_key:
        entries = [item for item in entries if str(item.get("candidate_key") or "") == str(candidate_key or "")]
    if lookback_window is not None and lookback_window > 0:
        entries = entries[-lookback_window:]
    if not entries:
        return 0.0
    active_entries = [
        item
        for item in entries
        if item.get("distribution_status") in {
            "ready_for_distribution",
            "ready_for_distribution_with_warnings",
            "already_distributed",
            "held_for_rotation",
        }
    ]
    return round(min(1.0, len(active_entries) / max(1, len(entries))), 4)


def _find_matching_publish_record(
    distribution_entry: dict[str, Any],
    platform_target: str,
    publish_entries: list[dict[str, Any]],
) -> dict[str, Any] | None:
    candidate_key = str(distribution_entry.get("candidate_key") or "")
    bundle_id = str(distribution_entry.get("delivery_bundle_id") or "")
    for item in publish_entries:
        if str(item.get("candidate_key") or "") != candidate_key:
            continue
        if str(item.get("delivery_bundle_id") or "") != bundle_id:
            continue
        if str(item.get("platform_target") or "") != platform_target:
            continue
        return item
    return None
