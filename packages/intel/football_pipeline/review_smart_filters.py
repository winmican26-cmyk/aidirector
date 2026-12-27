"""
Review Smart Filters — Batch 98

Creates deterministic, system-generated reusable filters from
review annotations, evidence cards, and queue data.

Not reviewer-authored — these are auto-generated convenience filters.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_review_smart_filters(
    review_annotations: dict[str, Any],
    review_evidence_cards: dict[str, Any],
    review_queue: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build deterministic smart filters from annotation/evidence/queue data."""
    if config is None:
        config = PipelineConfig()
    if not config.review_smart_filters_enabled:
        return {
            "smart_filters": [],
            "blockers": [{"reason": "review_smart_filters_disabled"}],
            "summary_stats": {"total_filters": 0, "total_matches": 0},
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

    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    all_keys = set(annotations_by_key.keys()) | set(cards_by_key.keys()) | set(queue_by_key.keys())

    filters: list[dict[str, Any]] = []

    # 1. high_confidence_unreviewed
    matches = []
    for key in sorted(all_keys):
        card = cards_by_key.get(key, {})
        queue_entry = queue_by_key.get(key, {})
        conf = float(card.get("refined_candidate_confidence", 0.0) or 0.0)
        status = str(queue_entry.get("review_state", card.get("review_status", "unreviewed")))
        if conf >= 0.70 and status == "unreviewed":
            matches.append(key)
    filters.append({
        "filter_id": "smart_high_confidence_unreviewed",
        "filter_name": "High Confidence Unreviewed",
        "filter_type": "confidence",
        "criteria": {"min_confidence": 0.70, "review_status_in": ["unreviewed"]},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "high",
        "rationale": "High-confidence reels that have not yet been reviewed.",
    })

    # 2. low_confidence_selected
    matches = []
    for key in sorted(all_keys):
        card = cards_by_key.get(key, {})
        conf = float(card.get("refined_candidate_confidence", 0.0) or 0.0)
        selected = bool(card.get("selected_for_export", False))
        effective = bool(card.get("effective_selected_for_export", selected))
        if conf < 0.40 and (selected or effective):
            matches.append(key)
    filters.append({
        "filter_id": "smart_low_confidence_selected",
        "filter_name": "Low Confidence Selected",
        "filter_type": "confidence",
        "criteria": {"max_confidence": 0.40, "effective_selected_for_export": True},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "high",
        "rationale": "Machine-selected reels with low confidence — may need review.",
    })

    # 3. override_candidates
    matches = []
    for key in sorted(all_keys):
        card = cards_by_key.get(key, {})
        focus = str(card.get("recommended_reviewer_focus", ""))
        if focus == "review_human_override":
            matches.append(key)
    filters.append({
        "filter_id": "smart_override_candidates",
        "filter_name": "Override Candidates",
        "filter_type": "evidence",
        "criteria": {"recommended_reviewer_focus": "review_human_override"},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "highest",
        "rationale": "Reels where human override changed machine decision.",
    })

    # 4. identity_check_required
    matches = []
    for key in sorted(all_keys):
        ann = annotations_by_key.get(key, {})
        tags = ann.get("annotation_tags", [])
        flags = ann.get("annotation_flags", {})
        card = cards_by_key.get(key, {})
        risk_points = card.get("risk_points", [])
        if "needs_identity_check" in tags or flags.get("flag_needs_identity_verification") or any("identity" in p.lower() for p in risk_points):
            matches.append(key)
    filters.append({
        "filter_id": "smart_identity_check_required",
        "filter_name": "Identity Check Required",
        "filter_type": "annotation",
        "criteria": {"has_badges_any": ["needs_identity_check"], "flag_needs_identity_verification": True},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "high",
        "rationale": "Reels flagged for identity verification.",
    })

    # 5. manual_trim_required
    matches = []
    for key in sorted(all_keys):
        ann = annotations_by_key.get(key, {})
        tags = ann.get("annotation_tags", [])
        flags = ann.get("annotation_flags", {})
        if "needs_manual_trim" in tags or flags.get("flag_needs_trim"):
            matches.append(key)
    filters.append({
        "filter_id": "smart_manual_trim_required",
        "filter_name": "Manual Trim Required",
        "filter_type": "annotation",
        "criteria": {"has_badges_any": ["needs_manual_trim"], "flag_needs_trim": True},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "medium",
        "rationale": "Reels flagged for manual trimming.",
    })

    # 6. publish_ready_candidates
    matches = []
    for key in sorted(all_keys):
        card = cards_by_key.get(key, {})
        ann = annotations_by_key.get(key, {})
        tags = ann.get("annotation_tags", [])
        selected = bool(card.get("effective_selected_for_export", card.get("selected_for_export", False)))
        conf = float(card.get("refined_candidate_confidence", 0.0) or 0.0)
        risk_points = card.get("risk_points", [])
        if selected and conf >= 0.70 and len(risk_points) == 0 and ("safe_to_publish" in tags or "high_visual_quality" in tags):
            matches.append(key)
    filters.append({
        "filter_id": "smart_publish_ready_candidates",
        "filter_name": "Publish Ready Candidates",
        "filter_type": "mixed",
        "criteria": {"effective_selected_for_export": True, "min_confidence": 0.70, "has_badges_any": ["safe_to_publish", "high_visual_quality"]},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "medium",
        "rationale": "High-confidence selected reels with no risk points and publish tags.",
    })

    # 7. material_change_recheck
    matches = []
    for key in sorted(all_keys):
        queue_entry = queue_by_key.get(key, {})
        if queue_entry.get("changed_since_last_run") and queue_entry.get("delta_reasons"):
            matches.append(key)
    filters.append({
        "filter_id": "smart_material_change_recheck",
        "filter_name": "Material Change Recheck",
        "filter_type": "evidence",
        "criteria": {"changed_since_last_run": True},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "high",
        "rationale": "Reels with material changes since last run.",
    })

    # 8. assigned_to_me_high_priority
    matches = []
    for key in sorted(all_keys):
        card = cards_by_key.get(key, {})
        conf = float(card.get("refined_candidate_confidence", 0.0) or 0.0)
        badges = card.get("review_badges", [])
        if "claimed_by_me" in badges and conf >= 0.70:
            matches.append(key)
    filters.append({
        "filter_id": "smart_assigned_to_me_high_priority",
        "filter_name": "My High-Priority Claims",
        "filter_type": "assignment",
        "criteria": {"has_badges_any": ["claimed_by_me"], "min_confidence": 0.70},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "highest",
        "rationale": "High-confidence reels claimed by current reviewer.",
    })

    # 9. excluded_but_high_interest
    matches = []
    for key in sorted(all_keys):
        card = cards_by_key.get(key, {})
        ann = annotations_by_key.get(key, {})
        tags = ann.get("annotation_tags", [])
        selected = bool(card.get("selected_for_export", False))
        effective = bool(card.get("effective_selected_for_export", selected))
        if not selected and not effective and "high_interest" in tags:
            matches.append(key)
    filters.append({
        "filter_id": "smart_excluded_but_high_interest",
        "filter_name": "Excluded But High Interest",
        "filter_type": "mixed",
        "criteria": {"effective_selected_for_export": False, "has_badges_any": ["high_interest"]},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "high",
        "rationale": "Excluded reels tagged as high interest — may deserve override.",
    })

    # 10. stable_low_priority_archive
    matches = []
    for key in sorted(all_keys):
        card = cards_by_key.get(key, {})
        queue_entry = queue_by_key.get(key, {})
        status = str(queue_entry.get("review_state", card.get("review_status", "")))
        changed = queue_entry.get("changed_since_last_run", False)
        conf = float(card.get("refined_candidate_confidence", 0.0) or 0.0)
        if status in ("approved", "rejected") and not changed and conf < 0.50:
            matches.append(key)
    filters.append({
        "filter_id": "smart_stable_low_priority_archive",
        "filter_name": "Stable Low-Priority Archive",
        "filter_type": "mixed",
        "criteria": {"review_status_in": ["approved", "rejected"], "changed_since_last_run": False, "max_confidence": 0.50},
        "matching_candidate_keys": matches,
        "match_count": len(matches),
        "filter_priority": "low",
        "rationale": "Reviewed stable items with low confidence — archive candidates.",
    })

    # Apply max filters cap.
    if config.max_smart_filters_per_run > 0:
        priority_order = {"highest": 0, "high": 1, "medium": 2, "low": 3}
        filters.sort(key=lambda f: (priority_order.get(f.get("filter_priority", "low"), 3), f["filter_id"]))
        filters = filters[:config.max_smart_filters_per_run]

    total_matches = sum(f["match_count"] for f in filters)

    return {
        "smart_filters": filters,
        "blockers": [],
        "summary_stats": {
            "total_filters": len(filters),
            "total_matches": total_matches,
        },
    }
