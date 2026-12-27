"""
Review Assignment Summary — Batch 95

Builds a current-state summary of assignment status across all reels.
Grouped by assignment status with summary stats and blockers.
Uses lazy expiry evaluation.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig
from .review_assignment import evaluate_assignment_state


def build_review_assignment_summary(
    review_actions_summary: dict[str, Any],
    *,
    reviewer_id: str,
    now_value: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build current-state assignment summary from review actions.

    Returns dict with:
        assigned_active: list of records with active claims
        assigned_released: list of records with released claims
        assigned_expired: list of records with expired claims
        assigned_overridden: list of records with overridden claims
        unassigned: list of records with no assignment
        summary_stats: counts and breakdown
        blockers: list of any blockers
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_assignment_enabled:
        return {
            "assigned_active": [],
            "assigned_released": [],
            "assigned_expired": [],
            "assigned_overridden": [],
            "unassigned": [],
            "summary_stats": {
                "total_candidates": 0,
                "total_assigned_active": 0,
                "total_assigned_to_current_reviewer": 0,
                "total_assigned_to_other_reviewers": 0,
                "total_unassigned": 0,
                "total_expired_claims": 0,
            },
            "blockers": [{"reason": "review_assignment_disabled"}],
        }

    records = review_actions_summary.get("all_review_actions", [])

    assigned_active: list[dict[str, Any]] = []
    assigned_released: list[dict[str, Any]] = []
    assigned_expired: list[dict[str, Any]] = []
    assigned_overridden: list[dict[str, Any]] = []
    unassigned: list[dict[str, Any]] = []

    total_owned_by_current = 0
    total_owned_by_other = 0
    total_expired = 0

    for record in records:
        key = str(record.get("representative_candidate_key") or "")
        if not key:
            continue

        state = evaluate_assignment_state(record, reviewer_id=reviewer_id, now_value=now_value, config=config)
        status = state["assignment_status"]
        is_expired = state["assignment_is_expired"]
        is_active = state["assignment_is_active"]
        owned_by_current = state["assignment_owned_by_current_reviewer"]

        # Enrich record with computed assignment metadata for queue consumption.
        enriched = dict(record)
        enriched["assignment_is_active"] = is_active
        enriched["assignment_is_expired"] = is_expired
        enriched["assignment_owned_by_current_reviewer"] = owned_by_current

        # Group by effective status (with lazy expiry).
        if is_expired:
            assigned_expired.append(enriched)
            total_expired += 1
        elif status == "assigned_active":
            assigned_active.append(enriched)
            if owned_by_current:
                total_owned_by_current += 1
            elif owned_by_current is False:
                total_owned_by_other += 1
        elif status == "assigned_released":
            assigned_released.append(enriched)
        elif status == "assigned_overridden":
            assigned_overridden.append(enriched)
        else:
            unassigned.append(enriched)

    total_candidates = len(records)

    return {
        "assigned_active": assigned_active,
        "assigned_released": assigned_released,
        "assigned_expired": assigned_expired,
        "assigned_overridden": assigned_overridden,
        "unassigned": unassigned,
        "summary_stats": {
            "total_candidates": total_candidates,
            "total_assigned_active": len(assigned_active),
            "total_assigned_to_current_reviewer": total_owned_by_current,
            "total_assigned_to_other_reviewers": total_owned_by_other,
            "total_unassigned": len(unassigned),
            "total_expired_claims": total_expired,
            "total_assigned_released": len(assigned_released),
            "total_assigned_overridden": len(assigned_overridden),
        },
        "blockers": [],
    }
