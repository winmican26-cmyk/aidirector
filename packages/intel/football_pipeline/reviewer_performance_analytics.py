"""
Reviewer Performance Analytics — Batch 100

Deterministic behavioral analytics from review action log + review state.
Not ML. Not judging quality. Not telling who is best.
Measures action counts, rates, behavior profiles, and confidence-aware anomalies.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_reviewer_performance_analytics(
    review_action_log_summary: dict[str, Any],
    review_actions_summary: dict[str, Any],
    final_review_surface_summary: dict[str, Any],
    final_decision_audit_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build per-reviewer performance analytics from review trail."""
    if config is None:
        config = PipelineConfig()
    if not config.reviewer_performance_analytics_enabled:
        return {
            "reviewer_analytics": [],
            "blockers": [{"reason": "reviewer_performance_analytics_disabled"}],
            "summary_stats": {"total_reviewers": 0},
        }

    # Build reviewer -> events mapping from action log.
    events_by_reviewer: dict[str, list[dict[str, Any]]] = {}
    for evt in review_action_log_summary.get("action_events", []):
        rid = str(evt.get("reviewer_id") or "unknown")
        events_by_reviewer.setdefault(rid, []).append(evt)

    # Build surface lookup for confidence data.
    surface_by_key: dict[str, dict[str, Any]] = {}
    for entry in final_review_surface_summary.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            surface_by_key[key] = entry

    # Build actions lookup for current state.
    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_actions_summary.get("all_review_actions", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            actions_by_key[key] = rec

    analytics: list[dict[str, Any]] = []

    for reviewer_id in sorted(events_by_reviewer.keys()):
        events = events_by_reviewer[reviewer_id]
        total_events = len(events)
        sessions = set(e.get("session_id") for e in events)
        candidates = set(e.get("representative_candidate_key") for e in events)

        # Count actions.
        approve_count = sum(1 for e in events if e.get("action_name") == "approve")
        reject_count = sum(1 for e in events if e.get("action_name") == "reject")
        override_count = sum(1 for e in events if e.get("action_name") == "override_for_export")
        undo_override_count = sum(1 for e in events if e.get("action_name") == "undo_override")
        pin_count = sum(1 for e in events if e.get("action_name") == "pin")
        unpin_count = sum(1 for e in events if e.get("action_name") == "unpin")
        note_count = sum(1 for e in events if e.get("action_name") == "add_note")

        # Machine alignment counts.
        machine_selected_confirmed = 0
        machine_selected_rejected = 0
        machine_excluded_confirmed = 0
        machine_excluded_overridden = 0
        effective_export_flip = 0
        high_confidence_reject = 0
        low_confidence_approve = 0

        for evt in events:
            key = str(evt.get("representative_candidate_key") or "")
            action = str(evt.get("action_name") or "")
            surface = surface_by_key.get(key, {})
            action_rec = actions_by_key.get(key, {})

            conf = float(surface.get("refined_candidate_confidence", 0.0) or 0.0)
            machine_selected = bool(surface.get("selected_for_export", False))
            effective = bool(action_rec.get("effective_selected_for_export", machine_selected))

            if action == "reject":
                if machine_selected:
                    machine_selected_rejected += 1
                if conf >= config.reviewer_high_confidence_threshold:
                    high_confidence_reject += 1
            elif action == "approve":
                if machine_selected:
                    machine_selected_confirmed += 1
                else:
                    machine_excluded_confirmed += 1
                if conf <= config.reviewer_low_confidence_threshold:
                    low_confidence_approve += 1
            elif action == "override_for_export":
                if not machine_selected:
                    machine_excluded_overridden += 1
                if conf <= config.reviewer_low_confidence_threshold:
                    low_confidence_approve += 1

        # Compute effective export flips.
        for evt in events:
            key = str(evt.get("representative_candidate_key") or "")
            surface = surface_by_key.get(key, {})
            action_rec = actions_by_key.get(key, {})
            machine_selected = bool(surface.get("selected_for_export", False))
            effective = bool(action_rec.get("effective_selected_for_export", machine_selected))
            if machine_selected != effective:
                effective_export_flip += 1

        # Compute rates.
        decision_actions = approve_count + reject_count + override_count + undo_override_count
        confirmation_rate = machine_selected_confirmed / max(decision_actions, 1)
        override_rate = override_count / max(decision_actions, 1)
        rejection_rate = reject_count / max(decision_actions, 1)
        export_flip_rate = effective_export_flip / max(decision_actions, 1)

        # Determine activity band.
        if total_events >= 25:
            band = "very_high"
        elif total_events >= 15:
            band = "high"
        elif total_events >= 8:
            band = "medium"
        elif total_events >= 1:
            band = "low"
        else:
            band = "minimal"

        # Determine behavior profile.
        profile = _determine_behavior_profile(
            confirmation_rate, override_rate, rejection_rate,
            export_flip_rate, total_events, decision_actions, config,
        )

        # Build rationale.
        rationale_parts: list[str] = []
        rationale_parts.append(f"{total_events} events across {len(sessions)} sessions")
        if override_rate > 0:
            rationale_parts.append(f"override_rate={override_rate:.2f}")
        if rejection_rate > 0:
            rationale_parts.append(f"rejection_rate={rejection_rate:.2f}")
        if high_confidence_reject > 0:
            rationale_parts.append(f"{high_confidence_reject} high-confidence rejections")
        if low_confidence_approve > 0:
            rationale_parts.append(f"{low_confidence_approve} low-confidence approvals/overrides")

        analytics.append({
            "reviewer_id": reviewer_id,
            "total_action_events": total_events,
            "total_sessions_touched": len(sessions),
            "total_candidates_touched": len(candidates),
            "approve_count": approve_count,
            "reject_count": reject_count,
            "override_for_export_count": override_count,
            "undo_override_count": undo_override_count,
            "pin_count": pin_count,
            "unpin_count": unpin_count,
            "note_count": note_count,
            "machine_selected_confirmed_count": machine_selected_confirmed,
            "machine_selected_rejected_count": machine_selected_rejected,
            "machine_excluded_confirmed_count": machine_excluded_confirmed,
            "machine_excluded_overridden_count": machine_excluded_overridden,
            "effective_export_flip_count": effective_export_flip,
            "confirmation_rate": round(confirmation_rate, 4),
            "override_rate": round(override_rate, 4),
            "rejection_rate": round(rejection_rate, 4),
            "export_flip_rate": round(export_flip_rate, 4),
            "high_confidence_reject_count": high_confidence_reject,
            "low_confidence_approve_count": low_confidence_approve,
            "reviewer_activity_band": band,
            "reviewer_behavior_profile": profile,
            "analytics_rationale": "; ".join(rationale_parts),
        })

    # Sort deterministically: total_action_events desc, reviewer_id asc.
    analytics.sort(key=lambda a: (-a["total_action_events"], a["reviewer_id"]))

    return {
        "reviewer_analytics": analytics,
        "blockers": [],
        "summary_stats": {
            "total_reviewers": len(analytics),
            "total_events": sum(a["total_action_events"] for a in analytics),
        },
    }


def _determine_behavior_profile(
    confirmation_rate: float, override_rate: float, rejection_rate: float,
    export_flip_rate: float, total_events: int, decision_actions: int, config: PipelineConfig,
) -> str:
    """Deterministic behavior profile from rates."""
    if total_events < config.minimum_events_for_reviewer_profile:
        return "insufficient_data"

    if confirmation_rate >= config.reviewer_confirmation_rate_strong_threshold and override_rate < 0.10:
        return "machine_aligned"

    if override_rate > config.reviewer_override_rate_high_threshold and export_flip_rate > 0.20:
        return "aggressive_overrider"

    if override_rate > 0.10 and override_rate <= config.reviewer_override_rate_high_threshold:
        return "selective_overrider"

    if rejection_rate > config.reviewer_rejection_rate_high_threshold:
        return "conservative_rejector"

    return "balanced_reviewer"
