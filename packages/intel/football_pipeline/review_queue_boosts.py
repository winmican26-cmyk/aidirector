"""
Review Queue Boosts — Batch 98

Adds evidence-aware queue priority boosts based on:
- override suggestions
- annotations
- evidence cards
- assignment state

Does NOT overwrite original priority — adds boosted fields alongside.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig

VALID_BOOSTED_PRIORITIES = {"urgent", "very_high", "high", "normal", "low"}


def build_review_queue_boosts(
    review_queue: dict[str, Any],
    review_annotations: dict[str, Any],
    review_evidence_cards: dict[str, Any],
    override_suggestions: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Apply deterministic queue boosts based on evidence and annotations."""
    if config is None:
        config = PipelineConfig()
    if not config.review_queue_boosts_enabled:
        return {
            "boosted_queue_entries": [],
            "blockers": [{"reason": "review_queue_boosts_disabled"}],
            "summary_stats": {
                "total_entries": 0,
                "total_boosted": 0,
                "urgent_count": 0,
                "very_high_count": 0,
                "high_count": 0,
                "normal_count": 0,
                "low_count": 0,
            },
        }

    # Build lookups.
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

    suggestions_by_key: dict[str, dict[str, Any]] = {}
    for s in override_suggestions.get("override_suggestions", []):
        key = str(s.get("representative_candidate_key") or "")
        # Keep strongest suggestion per key.
        if key not in suggestions_by_key:
            suggestions_by_key[key] = s
        else:
            existing_strength = suggestions_by_key[key].get("suggestion_strength", "weak")
            new_strength = s.get("suggestion_strength", "weak")
            strength_order = {"strong": 0, "moderate": 1, "weak": 2}
            if strength_order.get(new_strength, 2) < strength_order.get(existing_strength, 2):
                suggestions_by_key[key] = s

    boosted_entries: list[dict[str, Any]] = []

    for entry in review_queue.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        annotation_rec = annotations_by_key.get(key, {})
        card = cards_by_key.get(key, {})
        suggestion = suggestions_by_key.get(key)

        original_priority = str(entry.get("queue_priority", "review_needed"))
        review_status = str(entry.get("review_state", "unreviewed"))
        changed = bool(entry.get("changed_since_last_run", False))
        delta_reasons = entry.get("delta_reasons", [])
        confidence = float(entry.get("confidence", 0.0) or 0.0)
        selected = bool(entry.get("selected_for_export", False))

        tags = annotation_rec.get("annotation_tags", [])
        flags = annotation_rec.get("annotation_flags", {})
        risk_points = card.get("risk_points", [])
        badges = card.get("review_badges", [])

        boost_score = 0
        boost_reasons: list[str] = []

        # Rule 1: Strong override suggestion.
        if suggestion and suggestion.get("suggestion_strength") == "strong":
            boost_score += 50
            boost_reasons.append(f"Strong override suggestion: {suggestion['suggestion_type']}.")

        # Rule 2: Publish readiness for selected reel.
        if suggestion and suggestion.get("suggestion_type") == "suggest_publish_readiness_check":
            boost_score += 20
            boost_reasons.append("Publish readiness check recommended.")

        # Rule 3: Identity verification required.
        if suggestion and suggestion.get("suggestion_type") == "suggest_identity_check":
            boost_score += 30
            boost_reasons.append("Identity verification suggested.")

        # Rule 4: Material changes.
        if changed and delta_reasons:
            boost_score += 25
            boost_reasons.append("Material change since last run.")

        # Rule 5: Claimed by current reviewer and high confidence.
        if "claimed_by_me" in badges and confidence >= 0.70:
            boost_score += 15
            boost_reasons.append("High-confidence claim by current reviewer.")

        # Rule 6: Stable reviewed low-risk excluded — sink.
        if review_status in ("approved", "rejected") and not changed and len(risk_points) == 0 and not selected:
            boost_score -= 20
            boost_reasons.append("Stable reviewed, low-risk, excluded — archive priority.")

        # Rule 7: Confirmed low-priority archive items — sink.
        if review_status in ("approved", "rejected") and not changed and confidence < 0.50:
            boost_score -= 30
            boost_reasons.append("Stable low-confidence reviewed item — archive.")

        # Rule 8: Second review suggestion.
        if suggestion and suggestion.get("suggestion_type") == "suggest_second_review":
            boost_score += 20
            boost_reasons.append("Second review suggested.")

        # Rule 9: High interest tag on excluded.
        if "high_interest" in tags and not selected:
            boost_score += 15
            boost_reasons.append("Excluded but tagged high interest.")

        # Determine boosted_priority from score.
        if boost_score >= 50:
            boosted_priority = "urgent"
        elif boost_score >= 30:
            boosted_priority = "very_high"
        elif boost_score >= 10:
            boosted_priority = "high"
        elif boost_score > -10:
            boosted_priority = "normal"
        else:
            boosted_priority = "low"

        boost_applied = boost_score != 0

        boosted_entry = dict(entry)
        boosted_entry["boost_score"] = boost_score
        boosted_entry["boost_reasons"] = boost_reasons
        boosted_entry["boosted_priority"] = boosted_priority
        boosted_entry["boost_applied"] = boost_applied

        boosted_entries.append(boosted_entry)

    # Apply max boosted queue entries cap (only for entries with boost_applied).
    boosted_count = sum(1 for e in boosted_entries if e.get("boost_applied"))
    if config.max_boosted_queue_entries > 0 and boosted_count > config.max_boosted_queue_entries:
        # Sort by boost_score descending, keep top entries.
        non_boosted = [e for e in boosted_entries if not e.get("boost_applied")]
        to_boost = sorted(
            [e for e in boosted_entries if e.get("boost_applied")],
            key=lambda e: (-e.get("boost_score", 0), str(e.get("representative_candidate_key", ""))),
        )
        boosted_entries = to_boost[:config.max_boosted_queue_entries] + non_boosted
        # Re-sort by boosted_priority for deterministic output.
        priority_order = {"urgent": 0, "very_high": 1, "high": 2, "normal": 3, "low": 4}
        boosted_entries.sort(
            key=lambda e: (
                priority_order.get(e.get("boosted_priority", "normal"), 3),
                -e.get("boost_score", 0),
                str(e.get("representative_candidate_key", "")),
            )
        )

    # Compute stats.
    urgent = sum(1 for e in boosted_entries if e.get("boosted_priority") == "urgent")
    very_high = sum(1 for e in boosted_entries if e.get("boosted_priority") == "very_high")
    high = sum(1 for e in boosted_entries if e.get("boosted_priority") == "high")
    normal = sum(1 for e in boosted_entries if e.get("boosted_priority") == "normal")
    low = sum(1 for e in boosted_entries if e.get("boosted_priority") == "low")
    total_boosted = sum(1 for e in boosted_entries if e.get("boost_applied"))

    return {
        "boosted_queue_entries": boosted_entries,
        "blockers": [],
        "summary_stats": {
            "total_entries": len(boosted_entries),
            "total_boosted": total_boosted,
            "urgent_count": urgent,
            "very_high_count": very_high,
            "high_count": high,
            "normal_count": normal,
            "low_count": low,
        },
    }
