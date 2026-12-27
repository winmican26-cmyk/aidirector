"""
UI View Models — Batch 110

Transforms backend summaries into screen-specific, frontend-safe payloads.
Deterministic, compact, UI-ready schemas for each major screen.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import PipelineConfig


# --- Enum Normalization ---

PRIORITY_MAP = {
    "review_needed": "needs_review",
    "newly_added": "new",
    "material_change": "changed",
    "review_overridden": "overridden",
    "review_confirmed": "confirmed",
    "review_rejected": "rejected",
    "claimed_by_me_review_needed": "my_claim",
    "claimed_by_other_reviewer": "claimed_by_other",
    "expired_claim_review_needed": "expired_claim",
}

BOOSTED_PRIORITY_MAP = {
    "urgent": "urgent",
    "very_high": "high",
    "high": "high",
    "normal": "normal",
    "low": "low",
}

REVIEW_STATUS_MAP = {
    "unreviewed": "pending",
    "approved": "approved",
    "rejected": "rejected",
    "overridden_for_export": "overridden",
}

WORKLOAD_BAND_MAP = {
    "very_high": "overloaded",
    "high": "high",
    "medium": "medium",
    "low": "low",
    "idle": "idle",
}


def build_dashboard_view_model(
    operator_dashboard_summary: dict[str, Any] | None,
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build dashboard screen model from operator dashboard summary."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_view_models_enabled or not operator_dashboard_summary:
        return {
            "hero_metrics": [],
            "alert_cards": [],
            "attention_cards": [],
            "boosted_cards": [],
            "capacity_cards": [],
            "activity_cards": [],
            "summary_text": "No dashboard data available.",
        }

    dashboard = operator_dashboard_summary.get("dashboard", {})
    overview = dashboard.get("job_overview", {})
    pressure = dashboard.get("review_pressure", {})
    capacity = dashboard.get("reviewer_capacity", {})
    recent = dashboard.get("recent_activity", {})
    alerts = dashboard.get("operator_alerts", [])
    attention = dashboard.get("top_attention_candidates", [])
    boosted = dashboard.get("top_boosted_candidates", [])

    # Hero metrics.
    hero_metrics = [
        {"label": "Total Reels", "value": overview.get("total_reels", 0)},
        {"label": "Pending Review", "value": overview.get("pending_review", 0)},
        {"label": "Conflicts", "value": pressure.get("conflict_count", 0)},
        {"label": "Safe Actions Ready", "value": dashboard.get("execution_status", {}).get("safe_actions_ready_count", 0)},
    ]

    # Alert cards.
    alert_cards = []
    for alert in alerts[:config.max_dashboard_attention_cards]:
        alert_cards.append({
            "id": alert.get("alert_id"),
            "type": alert.get("alert_type"),
            "severity": alert.get("alert_severity"),
            "title": alert.get("alert_title"),
            "summary": alert.get("alert_summary"),
            "action": alert.get("recommended_operator_action"),
        })

    # Attention cards.
    attention_cards = []
    for c in attention[:config.max_dashboard_attention_cards]:
        attention_cards.append({
            "key": c.get("representative_candidate_key"),
            "label": c.get("representative_candidate_label"),
            "priority": PRIORITY_MAP.get(c.get("review_priority"), c.get("review_priority")),
            "confidence": c.get("refined_candidate_confidence"),
            "selected": c.get("selected_for_export"),
        })

    # Boosted cards.
    boosted_cards = []
    for b in boosted[:config.max_dashboard_boosted_cards]:
        boosted_cards.append({
            "key": b.get("representative_candidate_key"),
            "label": b.get("representative_candidate_label"),
            "boost_score": b.get("boost_score"),
            "reasons": b.get("boost_reasons", []),
        })

    # Capacity cards.
    capacity_cards = [
        {"band": WORKLOAD_BAND_MAP.get("very_high", "overloaded"), "count": capacity.get("very_high_load_count", 0)},
        {"band": WORKLOAD_BAND_MAP.get("high", "high"), "count": capacity.get("high_load_count", 0)},
        {"band": WORKLOAD_BAND_MAP.get("medium", "medium"), "count": capacity.get("medium_load_count", 0)},
        {"band": WORKLOAD_BAND_MAP.get("low", "low"), "count": capacity.get("low_load_count", 0)},
        {"band": WORKLOAD_BAND_MAP.get("idle", "idle"), "count": capacity.get("idle_count", 0)},
    ]

    # Activity cards.
    activity_cards = [
        {"label": "Total Events", "value": recent.get("timeline_total_events", 0)},
        {"label": "Executions", "value": recent.get("executions_count", 0)},
        {"label": "Rollbacks", "value": recent.get("rollbacks_count", 0)},
        {"label": "Latest Event", "value": recent.get("latest_event_time")},
    ]

    return {
        "hero_metrics": hero_metrics,
        "alert_cards": alert_cards,
        "attention_cards": attention_cards,
        "boosted_cards": boosted_cards,
        "capacity_cards": capacity_cards,
        "activity_cards": activity_cards,
        "summary_text": dashboard.get("operator_summary_rationale", "No summary available."),
    }


def build_review_queue_view_model(
    review_queue_summary: dict[str, Any] | None,
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build review queue screen model."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_view_models_enabled or not review_queue_summary:
        return {"queue_cards": [], "queue_stats": {}}

    entries = review_queue_summary.get("all_queue_entries", [])
    summary = review_queue_summary.get("summary", {})

    queue_cards = []
    for entry in entries[:config.max_review_queue_cards]:
        queue_cards.append({
            "candidate_key": entry.get("representative_candidate_key"),
            "label": entry.get("representative_candidate_label"),
            "priority": PRIORITY_MAP.get(entry.get("queue_priority"), entry.get("queue_priority")),
            "boosted_priority": None,
            "badges": [],
            "confidence": entry.get("confidence"),
            "rank": entry.get("rank"),
            "selected": entry.get("selected_for_export"),
            "effective_selected": entry.get("effective_selected_for_export"),
            "needs_attention": bool(entry.get("changed_since_last_run")),
            "recommended_focus": None,
            "exclusion_reason": None,
        })

    return {
        "queue_cards": queue_cards,
        "queue_stats": {
            "total": len(entries),
            "pending": summary.get("pending_count", 0),
            "confirmed": summary.get("confirmed_count", 0),
            "rejected": summary.get("rejected_count", 0),
        },
    }


def build_reviewer_inbox_view_model(
    reviewer_inbox_summary: dict[str, Any] | None,
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build reviewer inbox screen model."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_view_models_enabled or not reviewer_inbox_summary:
        return {"my_claims": [], "unclaimed": [], "expired_claims": [], "assigned_to_others": [], "filter_chips": []}

    inbox = reviewer_inbox_summary.get("execution_console", {})
    cards = []
    for entry in reviewer_inbox_summary.get("reviewer_inbox", {}).get("full_worklist", []):
        cards.append({
            "candidate_key": entry.get("representative_candidate_key"),
            "label": entry.get("representative_candidate_label"),
            "owned_by_me": entry.get("assignment_owned_by_current_reviewer"),
            "is_expired": entry.get("assignment_is_expired"),
            "confidence": entry.get("refined_candidate_confidence"),
        })
    cards = cards[:config.max_reviewer_inbox_cards]

    return {
        "my_claims": [c for c in cards if c.get("owned_by_me")][:config.max_reviewer_inbox_cards],
        "unclaimed": [c for c in cards if c.get("owned_by_me") is None][:config.max_reviewer_inbox_cards],
        "expired_claims": [c for c in cards if c.get("is_expired")][:config.max_reviewer_inbox_cards],
        "assigned_to_others": [c for c in cards if c.get("owned_by_me") is False][:config.max_reviewer_inbox_cards],
        "filter_chips": [],
    }


def build_reel_detail_view_models(
    final_review_surface_summary: dict[str, Any] | None = None,
    review_evidence_cards_summary: dict[str, Any] | None = None,
    review_annotations_summary: dict[str, Any] | None = None,
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build reel detail index keyed by candidate key."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_view_models_enabled:
        return {"entries": {}}

    entries: dict[str, Any] = {}

    # Surface entries.
    surface_by_key: dict[str, dict[str, Any]] = {}
    if final_review_surface_summary:
        for entry in final_review_surface_summary.get("all_review_entries", []):
            key = str(entry.get("representative_candidate_key") or "")
            if key:
                surface_by_key[key] = entry

    # Evidence cards.
    evidence_by_key: dict[str, dict[str, Any]] = {}
    if review_evidence_cards_summary:
        for card in review_evidence_cards_summary.get("evidence_cards", []):
            key = str(card.get("representative_candidate_key") or "")
            if key:
                evidence_by_key[key] = card

    # Annotations.
    ann_by_key: dict[str, dict[str, Any]] = {}
    if review_annotations_summary:
        for rec in review_annotations_summary.get("annotation_records", []):
            key = str(rec.get("representative_candidate_key") or "")
            if key:
                ann_by_key[key] = rec

    # Build entries.
    all_keys = sorted(set(surface_by_key.keys()) | set(evidence_by_key.keys()) | set(ann_by_key.keys()))
    for key in all_keys[:config.max_reel_detail_entries]:
        surface = surface_by_key.get(key, {})
        evidence = evidence_by_key.get(key, {})
        ann = ann_by_key.get(key, {})

        entries[key] = {
            "candidate_key": key,
            "label": surface.get("representative_candidate_label") or evidence.get("representative_candidate_label") or key,
            "presented_reel_path": surface.get("presented_reel_path"),
            "raw_reel_path": surface.get("raw_reel_path"),
            "final_export_path": evidence.get("final_export_path"),
            "rank": surface.get("final_reel_rank"),
            "score": surface.get("final_reel_score"),
            "confidence": surface.get("refined_candidate_confidence"),
            "review_status": REVIEW_STATUS_MAP.get(surface.get("review_status"), surface.get("review_status")),
            "decision_summary": surface.get("concise_decision_rationale"),
            "evidence_points": evidence.get("evidence_points", []),
            "risk_points": evidence.get("risk_points", []),
            "annotations": {
                "tags": ann.get("annotation_tags", []),
                "flags": ann.get("annotation_flags", {}),
                "summary": ann.get("annotation_summary"),
            },
        }

    return {"entries": entries}


def build_execution_console_view_model(
    review_execution_console_summary: dict[str, Any] | None = None,
    review_execution_confirmation_summary: dict[str, Any] | None = None,
    review_execution_receipt_summary: dict[str, Any] | None = None,
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build execution console screen model."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_view_models_enabled:
        return {"executable_cards": [], "manual_cards": [], "blocked_cards": [], "checklist": [], "ready_count": 0, "confirmation_status": None, "receipt_status": None}

    console = {}
    if review_execution_console_summary:
        console = review_execution_console_summary.get("execution_console", {})

    confirmation = {}
    if review_execution_confirmation_summary:
        confirmation = review_execution_confirmation_summary.get("confirmation_state", {})

    receipt = {}
    if review_execution_receipt_summary:
        receipt = review_execution_receipt_summary.get("execution_receipt", {})

    # Build action cards from console planned_actions.
    executable_cards = []
    manual_cards = []
    blocked_cards = []

    for action in console.get("planned_actions", [])[:config.max_execution_console_cards]:
        card = {
            "candidate_key": action.get("representative_candidate_key"),
            "label": action.get("representative_candidate_label"),
            "action": action.get("action_name"),
            "safe": action.get("safe_for_execution"),
            "requires_manual": action.get("requires_manual_confirmation"),
        }
        if action.get("safe_for_execution") and not action.get("requires_manual_confirmation"):
            executable_cards.append(card)
        elif action.get("requires_manual_confirmation"):
            manual_cards.append(card)
        else:
            blocked_cards.append(card)

    return {
        "executable_cards": executable_cards,
        "manual_cards": manual_cards,
        "blocked_cards": blocked_cards,
        "checklist": console.get("confirmation_checklist", []),
        "ready_count": len(executable_cards),
        "confirmation_status": confirmation.get("confirmation_status"),
        "receipt_status": receipt.get("receipt_status"),
    }


def build_session_plan_view_model(
    review_session_plans_summary: dict[str, Any] | None = None,
    review_session_plan_presets_summary: dict[str, Any] | None = None,
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build session plans screen model."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_view_models_enabled:
        return {"plan_cards": [], "preset_cards": []}

    plan_cards = []
    if review_session_plans_summary:
        for plan in review_session_plans_summary.get("review_session_plans", [])[:config.max_session_plan_cards]:
            plan_cards.append({
                "id": plan.get("plan_id"),
                "reviewer": plan.get("reviewer_id"),
                "type": plan.get("plan_type"),
                "priority": plan.get("plan_priority"),
                "action_count": plan.get("estimated_total_actions"),
                "safe_count": plan.get("estimated_safe_batch_actions"),
                "manual_count": plan.get("estimated_manual_actions"),
                "included_keys": plan.get("target_reel_keys", []),
                "safe_to_apply": plan.get("plan_type") == "fast_path_approval_session",
            })

    preset_cards = []
    if review_session_plan_presets_summary:
        for preset in review_session_plan_presets_summary.get("session_plan_presets", [])[:config.max_session_plan_cards]:
            preset_cards.append({
                "id": preset.get("preset_id"),
                "type": preset.get("preset_type"),
                "title": preset.get("preset_title"),
                "description": preset.get("preset_description"),
                "action_count": preset.get("recommended_action_count"),
                "included_keys": preset.get("included_reel_keys", []),
                "safe_to_apply": preset.get("safe_to_apply_directly"),
                "execution_mode": preset.get("execution_mode"),
            })

    return {
        "plan_cards": plan_cards,
        "preset_cards": preset_cards,
    }


def build_audit_timeline_view_model(
    unified_audit_timeline_summary: dict[str, Any] | None = None,
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build audit timeline screen model."""
    if config is None:
        config = PipelineConfig()
    if not config.ui_view_models_enabled or not unified_audit_timeline_summary:
        return {"event_cards": [], "filter_chips": [], "reviewer_counts": {}, "candidate_counts": {}, "headline_stats": {}}

    timeline = unified_audit_timeline_summary.get("timeline", {})
    events = timeline.get("timeline_events", [])
    by_type = timeline.get("events_by_type", {})
    by_reviewer = timeline.get("events_by_reviewer", {})
    by_candidate = timeline.get("events_by_candidate", {})
    tl_summary = timeline.get("timeline_summary", {})

    # Event cards.
    event_cards = []
    for event in events[:config.max_audit_timeline_cards]:
        event_cards.append({
            "id": event.get("event_id"),
            "type": event.get("event_type"),
            "time": event.get("event_time"),
            "severity": event.get("severity"),
            "summary": event.get("event_summary"),
            "reviewer": event.get("reviewer_id"),
            "candidate": event.get("candidate_key"),
        })

    # Filter chips.
    filter_chips = [{"type": t, "count": len(ids)} for t, ids in sorted(by_type.items())]

    # Grouping counts.
    reviewer_counts = {r: len(ids) for r, ids in sorted(by_reviewer.items())}
    candidate_counts = {c: len(ids) for c, ids in sorted(by_candidate.items())}

    return {
        "event_cards": event_cards,
        "filter_chips": filter_chips,
        "reviewer_counts": reviewer_counts,
        "candidate_counts": candidate_counts,
        "headline_stats": {
            "total_events": tl_summary.get("total_events", 0),
            "executions": tl_summary.get("total_executions", 0),
            "rollbacks": tl_summary.get("total_rollbacks", 0),
            "material_outcomes": tl_summary.get("total_material_outcomes", 0),
        },
    }
