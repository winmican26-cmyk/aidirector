"""
Review Override Suggestions — Batch 98

Deterministic suggestion layer that recommends:
- manual inclusion despite machine exclusion
- manual rejection despite machine inclusion
- second review, identity verification, trim check, publish readiness

No ML, no auto-approval. Pure rule-based recommendations from existing fields.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig

VALID_SUGGESTION_TYPES = {
    "suggest_include_despite_exclusion",
    "suggest_exclude_despite_selection",
    "suggest_second_review",
    "suggest_identity_check",
    "suggest_manual_trim",
    "suggest_publish_readiness_check",
}

VALID_SUGGESTED_ACTIONS = {
    "override_for_export", "reject", "pin", "add_note",
    "set_flag_publish_ready", "set_flag_needs_trim",
    "set_flag_needs_identity_verification", "request_second_review",
}

VALID_STRENGTH = {"strong", "moderate", "weak"}
VALID_PRIORITY = {"highest", "high", "medium", "low"}


def build_review_override_suggestions(
    review_surface: dict[str, Any],
    review_actions: dict[str, Any],
    review_queue: dict[str, Any],
    review_annotations: dict[str, Any],
    review_evidence_cards: dict[str, Any],
    reviewer_inbox: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build deterministic override suggestions from all review data."""
    if config is None:
        config = PipelineConfig()
    if not config.review_override_suggestions_enabled:
        return {
            "override_suggestions": [],
            "blockers": [{"reason": "review_override_suggestions_disabled"}],
            "summary_stats": {
                "total_suggestions": 0,
                "suggested_inclusions_count": 0,
                "suggested_exclusions_count": 0,
                "second_review_count": 0,
                "identity_check_count": 0,
                "manual_trim_count": 0,
                "publish_ready_count": 0,
            },
        }

    # Build lookups.
    surface_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_surface.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            surface_by_key[key] = entry

    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_actions.get("all_review_actions", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            actions_by_key[key] = rec

    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    annotations_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_annotations.get("annotation_records", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            annotations_by_key[key] = rec

    cards_by_key: dict[str, dict[str, Any]] = {}
    for card in review_evidence_cards.get("evidence_cards", []):
        key = str(card.get("representative_candidate_key") or "")
        if key:
            cards_by_key[key] = card

    inbox_by_key: dict[str, dict[str, Any]] = {}
    for entry in reviewer_inbox.get("full_worklist", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            inbox_by_key[key] = entry

    suggestions: list[dict[str, Any]] = []

    for key in sorted(surface_by_key.keys()):
        surface = surface_by_key[key]
        action_rec = actions_by_key.get(key, {})
        queue_entry = queue_by_key.get(key, {})
        annotation_rec = annotations_by_key.get(key, {})
        card = cards_by_key.get(key, {})
        inbox_entry = inbox_by_key.get(key, {})

        label = str(surface.get("representative_candidate_label") or key)
        selected = bool(surface.get("selected_for_export", False))
        effective_selected = bool(action_rec.get("effective_selected_for_export", selected))
        review_status = str(action_rec.get("review_status", "unreviewed"))
        confidence = float(surface.get("refined_candidate_confidence", 0.0) or 0.0)
        score = float(surface.get("final_reel_score", 0.0) or 0.0)
        rank = surface.get("final_reel_rank")
        tags = list(annotation_rec.get("annotation_tags", []))
        flags = annotation_rec.get("annotation_flags", {})
        evidence_points = list(card.get("evidence_points", []))
        risk_points = list(card.get("risk_points", []))
        badges = list(inbox_entry.get("review_badges", []))
        focus = str(card.get("recommended_reviewer_focus", ""))

        # Apply deterministic suggestion rules.
        entry_suggestions = _generate_suggestions_for_entry(
            key, label, selected, effective_selected, review_status,
            confidence, score, rank, tags, flags, evidence_points,
            risk_points, badges, focus, config,
        )
        suggestions.extend(entry_suggestions)

    # Apply max suggestions cap.
    if config.max_override_suggestions_per_run > 0:
        # Sort by priority, then strength, then key.
        priority_order = {"highest": 0, "high": 1, "medium": 2, "low": 3}
        strength_order = {"strong": 0, "moderate": 1, "weak": 2}
        suggestions.sort(
            key=lambda s: (
                priority_order.get(s.get("suggestion_priority", "low"), 3),
                strength_order.get(s.get("suggestion_strength", "weak"), 2),
                str(s.get("representative_candidate_key", "")),
            )
        )
        suggestions = suggestions[:config.max_override_suggestions_per_run]

    # Compute summary stats.
    stats = _compute_suggestion_stats(suggestions)

    return {
        "override_suggestions": suggestions,
        "blockers": [],
        "summary_stats": stats,
    }


def _generate_suggestions_for_entry(
    key: str, label: str, selected: bool, effective_selected: bool, review_status: str,
    confidence: float, score: float, rank, tags: list[str], flags: dict[str, bool],
    evidence_points: list[str], risk_points: list[str], badges: list[str], focus: str,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Apply deterministic suggestion rules for one reel entry."""
    suggestions: list[dict[str, Any]] = []

    # A. Suggest include despite exclusion.
    if not selected and not effective_selected:
        triggers: list[str] = []
        if "high_interest" in tags:
            triggers.append("Tag 'high_interest' suggests inclusion value.")
        if "safe_to_publish" in tags:
            triggers.append("Tag 'safe_to_publish' supports inclusion.")
        if confidence >= config.high_confidence_override_suggestion_threshold:
            triggers.append(f"High confidence ({confidence:.3f}) above threshold ({config.high_confidence_override_suggestion_threshold:.2f}).")
        if focus == "review_human_override":
            triggers.append("Evidence card suggests human override focus.")
        if "high_confidence" in badges or "high_confidence_machine" in tags:
            triggers.append("High confidence badge/tag present.")

        if triggers:
            strength = "strong" if len(triggers) >= 3 else ("moderate" if len(triggers) >= 2 else "weak")
            priority = "highest" if strength == "strong" else ("high" if strength == "moderate" else "medium")
            suggestions.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "suggestion_type": "suggest_include_despite_exclusion",
                "suggestion_strength": strength,
                "suggestion_priority": priority,
                "suggested_action": "override_for_export",
                "explanation_points": triggers,
                "supporting_tags": [t for t in tags if t in ("high_interest", "safe_to_publish", "high_confidence_machine")],
                "supporting_badges": [b for b in badges if b in ("high_confidence",)],
                "supporting_risk_points": [],
                "supporting_evidence_points": evidence_points[:3],
                "current_review_status": review_status,
                "selected_for_export": selected,
                "effective_selected_for_export": effective_selected,
                "final_reel_rank": rank,
                "final_reel_score": round(score, 4),
                "refined_candidate_confidence": round(confidence, 4),
                "recommended_reviewer_focus": focus,
            })

    # B. Suggest exclude despite selection.
    if selected or effective_selected:
        exclusion_triggers: list[str] = []
        if "not_publish_ready" in tags:
            exclusion_triggers.append("Tag 'not_publish_ready' suggests exclusion.")
        if "low_visual_quality" in tags:
            exclusion_triggers.append("Tag 'low_visual_quality' suggests exclusion.")
        if "unclear_evidence" in tags:
            exclusion_triggers.append("Tag 'unclear_evidence' raises doubt.")
        if flags.get("flag_needs_identity_verification"):
            exclusion_triggers.append("Identity verification flag is set.")
        if confidence < config.low_confidence_exclusion_suggestion_threshold:
            exclusion_triggers.append(f"Low confidence ({confidence:.3f}) below threshold ({config.low_confidence_exclusion_suggestion_threshold:.2f}).")
        if len(risk_points) >= 2:
            exclusion_triggers.append(f"Multiple risk points present ({len(risk_points)}).")

        if exclusion_triggers:
            strength = "strong" if len(exclusion_triggers) >= 3 else ("moderate" if len(exclusion_triggers) >= 2 else "weak")
            priority = "highest" if strength == "strong" else ("high" if strength == "moderate" else "medium")
            suggestions.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "suggestion_type": "suggest_exclude_despite_selection",
                "suggestion_strength": strength,
                "suggestion_priority": priority,
                "suggested_action": "reject",
                "explanation_points": exclusion_triggers,
                "supporting_tags": [t for t in tags if t in ("not_publish_ready", "low_visual_quality", "unclear_evidence")],
                "supporting_badges": [b for b in badges if b in ("low_confidence",)],
                "supporting_risk_points": risk_points[:3],
                "supporting_evidence_points": evidence_points[:2],
                "current_review_status": review_status,
                "selected_for_export": selected,
                "effective_selected_for_export": effective_selected,
                "final_reel_rank": rank,
                "final_reel_score": round(score, 4),
                "refined_candidate_confidence": round(confidence, 4),
                "recommended_reviewer_focus": focus,
            })

    # C. Suggest second review.
    second_review_triggers: list[str] = []
    if "needs_second_review" in tags:
        second_review_triggers.append("Tag 'needs_second_review' explicitly requests second review.")
    strong_evidence = any("high confidence" in p.lower() or "strong evidence" in p.lower() for p in evidence_points)
    strong_risk = len(risk_points) >= 2
    if strong_evidence and strong_risk:
        second_review_triggers.append("Both strong evidence and strong risk points present.")
    if selected and review_status == "rejected":
        second_review_triggers.append("Machine selected but human rejected.")
    if review_status == "overridden_for_export":
        second_review_triggers.append("Human override changed machine exclusion.")

    if second_review_triggers:
        strength = "strong" if len(second_review_triggers) >= 2 else "moderate"
        priority = "high" if strength == "strong" else "medium"
        suggestions.append({
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "suggestion_type": "suggest_second_review",
            "suggestion_strength": strength,
            "suggestion_priority": priority,
            "suggested_action": "pin",
            "explanation_points": second_review_triggers,
            "supporting_tags": [t for t in tags if t == "needs_second_review"],
            "supporting_badges": badges[:3],
            "supporting_risk_points": risk_points[:3],
            "supporting_evidence_points": evidence_points[:3],
            "current_review_status": review_status,
            "selected_for_export": selected,
            "effective_selected_for_export": effective_selected,
            "final_reel_rank": rank,
            "final_reel_score": round(score, 4),
            "refined_candidate_confidence": round(confidence, 4),
            "recommended_reviewer_focus": focus,
        })

    # D. Suggest identity check.
    identity_triggers: list[str] = []
    if "needs_identity_check" in tags:
        identity_triggers.append("Tag 'needs_identity_check' present.")
    if flags.get("flag_needs_identity_verification"):
        identity_triggers.append("Identity verification flag is set.")
    if any("identity" in p.lower() for p in risk_points):
        identity_triggers.append("Risk points include identity uncertainty.")

    if identity_triggers:
        strength = "strong" if len(identity_triggers) >= 2 else "moderate"
        suggestions.append({
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "suggestion_type": "suggest_identity_check",
            "suggestion_strength": strength,
            "suggestion_priority": "high" if strength == "strong" else "medium",
            "suggested_action": "set_flag_needs_identity_verification",
            "explanation_points": identity_triggers,
            "supporting_tags": [t for t in tags if t == "needs_identity_check"],
            "supporting_badges": [],
            "supporting_risk_points": [p for p in risk_points if "identity" in p.lower()],
            "supporting_evidence_points": [],
            "current_review_status": review_status,
            "selected_for_export": selected,
            "effective_selected_for_export": effective_selected,
            "final_reel_rank": rank,
            "final_reel_score": round(score, 4),
            "refined_candidate_confidence": round(confidence, 4),
            "recommended_reviewer_focus": focus,
        })

    # E. Suggest manual trim.
    trim_triggers: list[str] = []
    if "needs_manual_trim" in tags:
        trim_triggers.append("Tag 'needs_manual_trim' present.")
    if flags.get("flag_needs_trim"):
        trim_triggers.append("Manual trim flag is set.")

    if trim_triggers:
        suggestions.append({
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "suggestion_type": "suggest_manual_trim",
            "suggestion_strength": "strong",
            "suggestion_priority": "medium",
            "suggested_action": "set_flag_needs_trim",
            "explanation_points": trim_triggers,
            "supporting_tags": [t for t in tags if t == "needs_manual_trim"],
            "supporting_badges": [],
            "supporting_risk_points": [],
            "supporting_evidence_points": [],
            "current_review_status": review_status,
            "selected_for_export": selected,
            "effective_selected_for_export": effective_selected,
            "final_reel_rank": rank,
            "final_reel_score": round(score, 4),
            "refined_candidate_confidence": round(confidence, 4),
            "recommended_reviewer_focus": focus,
        })

    # F. Suggest publish readiness check.
    if selected or effective_selected:
        publish_triggers: list[str] = []
        if confidence >= config.high_confidence_override_suggestion_threshold:
            publish_triggers.append(f"High confidence ({confidence:.3f}).")
        if len(risk_points) == 0:
            publish_triggers.append("No risk points detected.")
        if "safe_to_publish" in tags:
            publish_triggers.append("Tag 'safe_to_publish' present.")
        if "high_visual_quality" in tags:
            publish_triggers.append("Tag 'high_visual_quality' present.")

        if len(publish_triggers) >= 2:
            strength = "strong" if len(publish_triggers) >= 3 else "moderate"
            suggestions.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "suggestion_type": "suggest_publish_readiness_check",
                "suggestion_strength": strength,
                "suggestion_priority": "medium",
                "suggested_action": "set_flag_publish_ready",
                "explanation_points": publish_triggers,
                "supporting_tags": [t for t in tags if t in ("safe_to_publish", "high_visual_quality")],
                "supporting_badges": [b for b in badges if b in ("high_confidence",)],
                "supporting_risk_points": [],
                "supporting_evidence_points": evidence_points[:2],
                "current_review_status": review_status,
                "selected_for_export": selected,
                "effective_selected_for_export": effective_selected,
                "final_reel_rank": rank,
                "final_reel_score": round(score, 4),
                "refined_candidate_confidence": round(confidence, 4),
                "recommended_reviewer_focus": focus,
            })

    return suggestions


def _compute_suggestion_stats(suggestions: list[dict[str, Any]]) -> dict[str, int]:
    """Compute summary counts by suggestion type."""
    stats: dict[str, int] = {
        "total_suggestions": len(suggestions),
        "suggested_inclusions_count": 0,
        "suggested_exclusions_count": 0,
        "second_review_count": 0,
        "identity_check_count": 0,
        "manual_trim_count": 0,
        "publish_ready_count": 0,
    }
    for s in suggestions:
        st = s.get("suggestion_type", "")
        if st == "suggest_include_despite_exclusion":
            stats["suggested_inclusions_count"] += 1
        elif st == "suggest_exclude_despite_selection":
            stats["suggested_exclusions_count"] += 1
        elif st == "suggest_second_review":
            stats["second_review_count"] += 1
        elif st == "suggest_identity_check":
            stats["identity_check_count"] += 1
        elif st == "suggest_manual_trim":
            stats["manual_trim_count"] += 1
        elif st == "suggest_publish_readiness_check":
            stats["publish_ready_count"] += 1
    return stats
