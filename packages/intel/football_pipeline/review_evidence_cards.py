"""
Review Evidence Cards — Batch 97

Generates compact, UI-ready evidence cards per reel from existing
pipeline data (review surface, review actions, queue, assignment, inbox).

Does NOT invent football semantics — packages available signals deterministically.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_review_evidence_cards(
    review_surface: dict[str, Any],
    review_actions: dict[str, Any],
    review_queue: dict[str, Any],
    review_assignment_summary: dict[str, Any],
    reviewer_inbox: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build one evidence card per reel from available pipeline data."""
    if config is None:
        config = PipelineConfig()
    if not config.review_evidence_cards_enabled:
        return {
            "evidence_cards": [],
            "summary_stats": {"total_cards": 0},
            "blockers": [{"reason": "review_evidence_cards_disabled"}],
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

    # Build inbox lookup for review_priority and badges.
    inbox_by_key: dict[str, dict[str, Any]] = {}
    for entry in reviewer_inbox.get("full_worklist", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            inbox_by_key[key] = entry

    cards: list[dict[str, Any]] = []

    for key in sorted(surface_by_key.keys()):
        surface = surface_by_key[key]
        action_rec = actions_by_key.get(key, {})
        queue_entry = queue_by_key.get(key, {})
        inbox_entry = inbox_by_key.get(key, {})

        label = str(surface.get("representative_candidate_label") or key)
        rank = surface.get("final_reel_rank")
        score = float(surface.get("final_reel_score", 0.0) or 0.0)
        confidence = float(surface.get("refined_candidate_confidence", 0.0) or 0.0)
        selected = bool(surface.get("selected_for_export", False))
        effective_selected = bool(action_rec.get("effective_selected_for_export", selected))
        review_status = str(action_rec.get("review_status", "unreviewed"))
        review_priority = str(inbox_entry.get("review_priority", ""))
        review_badges = list(inbox_entry.get("review_badges", []))
        assignment_status = str(inbox_entry.get("assignment_status", "unassigned"))
        delta_reasons = list(queue_entry.get("delta_reasons", []))
        changed = bool(queue_entry.get("changed_since_last_run", False))
        presented_path = surface.get("presented_reel_path")
        final_export_path = surface.get("final_export_path")

        machine_summary = _build_machine_decision_summary(
            rank, score, confidence, selected, review_status, config,
        )
        human_summary = _build_human_decision_summary(
            review_status, action_rec,
        )
        evidence_points = _build_evidence_points(
            key, label, rank, score, confidence, selected, effective_selected,
            review_status, changed, delta_reasons, assignment_status,
            inbox_entry, queue_entry, action_rec,
        )
        risk_points = _build_risk_points(
            key, label, rank, score, confidence, selected, effective_selected,
            review_status, changed, delta_reasons, assignment_status,
            inbox_entry, queue_entry, action_rec,
        )
        focus = _determine_recommended_reviewer_focus(
            review_status, changed, assignment_status,
            selected, effective_selected, confidence,
            action_rec, queue_entry, inbox_entry,
        )

        card = {
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "final_reel_rank": rank,
            "final_reel_score": round(score, 4),
            "refined_candidate_confidence": round(confidence, 4),
            "selected_for_export": selected,
            "effective_selected_for_export": effective_selected,
            "review_status": review_status,
            "review_priority": review_priority,
            "review_badges": review_badges,
            "assignment_status": assignment_status,
            "delta_reasons": delta_reasons,
            "machine_decision_summary": machine_summary,
            "human_decision_summary": human_summary,
            "evidence_points": evidence_points,
            "risk_points": risk_points,
            "recommended_reviewer_focus": focus,
            "presented_reel_path": presented_path,
            "final_export_path": final_export_path,
        }
        cards.append(card)

    stats = _compute_evidence_card_stats(cards)
    return {
        "evidence_cards": cards,
        "summary_stats": stats,
        "blockers": [],
    }


def _build_machine_decision_summary(
    rank, score: float, confidence: float, selected: bool, review_status: str, config: PipelineConfig,
) -> str:
    """Short machine-decision sentence."""
    parts: list[str] = []
    if rank is not None:
        parts.append(f"Ranked #{rank}")
    if score > 0:
        parts.append(f"score {score:.3f}")
    if confidence > 0:
        parts.append(f"confidence {confidence:.3f}")
    parts.append("Selected for export" if selected else "Excluded from export")
    return ". ".join(parts) + "."


def _build_human_decision_summary(review_status: str, action_rec: dict[str, Any]) -> str:
    """Short human-decision sentence."""
    if review_status == "approved":
        return "Reviewer approved this reel for export."
    if review_status == "rejected":
        return "Reviewer rejected this reel."
    if review_status == "overridden_for_export":
        reason = action_rec.get("override_reason")
        if reason:
            return f"Human override forced export: {reason}."
        return "Human override forced export."
    if review_status == "unreviewed":
        return "Reel remains unreviewed."
    return f"Review status: {review_status}."


def _build_evidence_points(
    key: str, label: str, rank, score: float, confidence: float,
    selected: bool, effective_selected: bool, review_status: str,
    changed: bool, delta_reasons: list[str], assignment_status: str,
    inbox_entry: dict[str, Any], queue_entry: dict[str, Any], action_rec: dict[str, Any],
) -> list[str]:
    """Deterministic evidence list from available signals."""
    points: list[str] = []

    if rank is not None and score > 0:
        points.append(f"Ranked #{rank} with final reel score {score:.3f}.")
    elif score > 0:
        points.append(f"Final reel score {score:.3f}.")

    if confidence > 0:
        points.append(f"Refined candidate confidence is {confidence:.3f}.")

    if review_status == "approved":
        points.append("Reviewer confirmed export selection.")
    elif review_status == "overridden_for_export":
        points.append("Human override changed export outcome.")

    assigned = inbox_entry.get("assigned_reviewer_id")
    if assignment_status == "assigned_active" and assigned:
        points.append(f"Claim currently assigned to {assigned}.")

    if changed and delta_reasons:
        for reason in delta_reasons:
            points.append(f"Candidate changed materially: {reason}.")

    if selected and review_status == "unreviewed":
        points.append("Machine selected this reel for export.")

    if not selected and confidence >= 0.70:
        points.append("High machine confidence but excluded from export.")

    badges = inbox_entry.get("review_badges", [])
    if "high_confidence" in badges:
        points.append("Flagged as high confidence.")
    if "claimed_by_me" in badges:
        points.append("Claimed by current reviewer.")

    return points


def _build_risk_points(
    key: str, label: str, rank, score: float, confidence: float,
    selected: bool, effective_selected: bool, review_status: str,
    changed: bool, delta_reasons: list[str], assignment_status: str,
    inbox_entry: dict[str, Any], queue_entry: dict[str, Any], action_rec: dict[str, Any],
) -> list[str]:
    """Deterministic risk list from weak/conflicting states."""
    points: list[str] = []

    if confidence < 0.40:
        points.append("Low refined confidence below typical export threshold.")

    if assignment_status == "assigned_active":
        assigned = inbox_entry.get("assigned_reviewer_id")
        current_reviewer = inbox_entry.get("assignment_owned_by_current_reviewer")
        if current_reviewer is False:
            points.append("Assignment currently owned by another reviewer.")

    if review_status == "unreviewed":
        points.append("Candidate remains unreviewed.")

    if review_status == "overridden_for_export":
        points.append("Decision changed after human override.")

    if changed and delta_reasons:
        points.append("Material change detected since last run.")

    if selected and not effective_selected and review_status == "rejected":
        points.append("Excluded from export by review rejection.")

    if not selected and not effective_selected and review_status == "unreviewed":
        if confidence < 0.50:
            points.append("Excluded from export by confidence gate.")

    return points


def _determine_recommended_reviewer_focus(
    review_status: str, changed: bool, assignment_status: str,
    selected: bool, effective_selected: bool, confidence: float,
    action_rec: dict[str, Any], queue_entry: dict[str, Any], inbox_entry: dict[str, Any],
) -> str:
    """Single deterministic focus label based on strongest applicable rule.

    Priority order (highest first):
    1. assignment_conflict
    2. human_override
    3. material_change
    4. unreviewed_high_priority_selected
    5. low_confidence_unresolved
    6. stable_selected
    7. stable_excluded
    8. low_priority_archive_check
    """
    # Assignment conflict.
    if assignment_status == "assigned_active":
        owned = inbox_entry.get("assignment_owned_by_current_reviewer")
        if owned is False:
            return "review_assignment_conflict"

    # Human override.
    if review_status == "overridden_for_export":
        return "review_human_override"

    # Material change.
    if changed and queue_entry.get("delta_reasons"):
        return "review_material_change"

    # Unreviewed high-priority selected.
    if review_status == "unreviewed" and selected:
        return "confirm_export"

    # Low confidence unresolved.
    if review_status == "unreviewed" and confidence < 0.50:
        return "review_machine_decision"

    # Stable selected.
    if effective_selected and review_status in ("approved", "unreviewed"):
        return "ready_for_publish_check"

    # Identity/quality review for unreviewed.
    if review_status == "unreviewed":
        return "review_identity"

    # Stable excluded.
    if not effective_selected:
        return "low_priority_archive_check"

    return "low_priority_archive_check"


def _compute_evidence_card_stats(cards: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute summary stats from evidence cards."""
    total = len(cards)
    total_with_evidence = sum(1 for c in cards if c.get("evidence_points"))
    total_with_risks = sum(1 for c in cards if c.get("risk_points"))
    total_selected = sum(1 for c in cards if c.get("effective_selected_for_export"))
    total_unreviewed = sum(1 for c in cards if c.get("review_status") == "unreviewed")

    focus_counts: dict[str, int] = {}
    for c in cards:
        focus = c.get("recommended_reviewer_focus", "")
        if focus:
            focus_counts[focus] = focus_counts.get(focus, 0) + 1

    return {
        "total_cards": total,
        "total_with_evidence_points": total_with_evidence,
        "total_with_risk_points": total_with_risks,
        "total_selected_for_export": total_selected,
        "total_unreviewed": total_unreviewed,
        "focus_distribution": focus_counts,
    }
