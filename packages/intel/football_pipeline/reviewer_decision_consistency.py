"""
Reviewer Decision Consistency — Batch 100

Deterministic consistency measurement from action log + surface + annotations.
Groups decisions by coarse patterns and measures within-group agreement.
Not ML. Not judging football quality. Pure rule-based pattern analysis.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_reviewer_decision_consistency(
    review_action_log_summary: dict[str, Any],
    final_review_surface_summary: dict[str, Any],
    review_annotations_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build per-reviewer decision consistency from review trail."""
    if config is None:
        config = PipelineConfig()
    if not config.reviewer_decision_consistency_enabled:
        return {
            "reviewer_consistency": [],
            "blockers": [{"reason": "reviewer_decision_consistency_disabled"}],
            "summary_stats": {"total_reviewers": 0},
        }

    # Build surface lookup.
    surface_by_key: dict[str, dict[str, Any]] = {}
    for entry in final_review_surface_summary.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            surface_by_key[key] = entry

    # Build annotations lookup.
    annotations_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_annotations_summary.get("annotation_records", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            annotations_by_key[key] = rec

    # Group events by reviewer.
    events_by_reviewer: dict[str, list[dict[str, Any]]] = {}
    for evt in review_action_log_summary.get("action_events", []):
        rid = str(evt.get("reviewer_id") or "unknown")
        events_by_reviewer.setdefault(rid, []).append(evt)

    consistency_entries: list[dict[str, Any]] = []

    for reviewer_id in sorted(events_by_reviewer.keys()):
        events = events_by_reviewer[reviewer_id]
        total_events = len(events)

        # Build pattern groups.
        pattern_groups: dict[str, list[dict[str, Any]]] = {}
        for evt in events:
            key = str(evt.get("representative_candidate_key") or "")
            surface = surface_by_key.get(key, {})
            ann = annotations_by_key.get(key, {})

            conf = float(surface.get("refined_candidate_confidence", 0.0) or 0.0)
            machine_selected = bool(surface.get("selected_for_export", False))

            # Coarse confidence band.
            if conf >= 0.70:
                conf_band = "high"
            elif conf <= 0.40:
                conf_band = "low"
            else:
                conf_band = "medium"

            # Annotation pattern.
            tags = ann.get("annotation_tags", [])
            ann_pattern = "none"
            if "high_interest" in tags or "safe_to_publish" in tags:
                ann_pattern = "positive_tags"
            elif "needs_identity_check" in tags or "needs_manual_trim" in tags or "not_publish_ready" in tags:
                ann_pattern = "caution_tags"

            # Decision direction.
            action = str(evt.get("action_name") or "")
            if action in ("approve", "override_for_export"):
                decision = "confirm"
            elif action == "reject":
                decision = "reject"
            else:
                decision = "other"

            pattern_key = f"{machine_selected}_{conf_band}_{ann_pattern}"
            pattern_groups.setdefault(pattern_key, []).append({
                "event": evt,
                "decision": decision,
                "key": key,
            })

        # Filter to groups with minimum size.
        analyzable_groups = {
            k: v for k, v in pattern_groups.items()
            if len(v) >= config.minimum_pattern_group_size_for_consistency
        }

        # Compute consistency within groups.
        same_pattern_repeat = 0
        same_pattern_inconsistent = 0
        high_conf_selected_consistent = 0
        high_conf_selected_total = 0
        low_conf_excluded_consistent = 0
        low_conf_excluded_total = 0
        override_consistent = 0
        override_total = 0
        annotation_sensitive_consistent = 0
        annotation_sensitive_total = 0

        for pattern_key, group_events in analyzable_groups.items():
            decisions = [g["decision"] for g in group_events]
            unique_decisions = set(d for d in decisions if d != "other")

            if len(unique_decisions) <= 1:
                same_pattern_repeat += len(group_events)
            else:
                same_pattern_repeat += sum(1 for d in decisions if d == max(set(decisions) - {"other"} | {"other"}, key=decisions.count))
                same_pattern_inconsistent += sum(1 for d in decisions if d != max(set(decisions) - {"other"} | {"other"}, key=decisions.count))

            # Specific pattern checks.
            parts = pattern_key.split("_")
            conf_band = parts[1] if len(parts) > 1 else "medium"
            ann_pattern = parts[2] if len(parts) > 2 else "none"

            if conf_band == "high":
                high_conf_selected_total += len(group_events)
                confirm_count = sum(1 for d in decisions if d == "confirm")
                high_conf_selected_consistent += confirm_count

            if conf_band == "low":
                low_conf_excluded_total += len(group_events)
                reject_count = sum(1 for d in decisions if d == "reject")
                low_conf_excluded_consistent += reject_count

            if "override" in [str(g["event"].get("action_name", "")) for g in group_events]:
                override_total += len(group_events)
                override_actions = sum(1 for g in group_events if "override" in str(g["event"].get("action_name", "")))
                override_consistent += override_actions

            if ann_pattern != "none":
                annotation_sensitive_total += len(group_events)
                # Consistent if same decision dominates.
                if len(unique_decisions) <= 1:
                    annotation_sensitive_consistent += len(group_events)
                else:
                    annotation_sensitive_consistent += sum(1 for d in decisions if d == max(set(decisions) - {"other"} | {"other"}, key=decisions.count))

        total_analyzable = sum(len(v) for v in analyzable_groups.values())
        if total_analyzable > 0:
            consistency_score = same_pattern_repeat / total_analyzable
        else:
            consistency_score = 0.0

        # Determine band.
        if total_events < config.minimum_events_for_reviewer_profile:
            consistency_band = "insufficient_data"
        elif consistency_score >= 0.80:
            consistency_band = "high"
        elif consistency_score >= 0.60:
            consistency_band = "moderate"
        elif consistency_score >= config.reviewer_consistency_low_threshold:
            consistency_band = "mixed"
        else:
            consistency_band = "low"

        # Flags.
        flags: list[str] = []
        if high_conf_selected_total > 0 and (high_conf_selected_consistent / max(high_conf_selected_total, 1)) < 0.50:
            flags.append("frequent_high_confidence_rejections")
        if low_conf_excluded_total > 0 and (low_conf_excluded_consistent / max(low_conf_excluded_total, 1)) < 0.50:
            flags.append("frequent_low_confidence_overrides")
        if same_pattern_inconsistent > same_pattern_repeat and total_analyzable >= 4:
            flags.append("mixed_behavior_on_similar_cases")
        if consistency_band == "high":
            flags.append("stable_machine_alignment" if consistency_score >= 0.90 else "stable_override_pattern")

        # High/low confidence rates.
        hc_rate = high_conf_selected_consistent / max(high_conf_selected_total, 1)
        lc_rate = low_conf_excluded_consistent / max(low_conf_excluded_total, 1)

        rationale_parts: list[str] = []
        rationale_parts.append(f"{total_events} decision events")
        rationale_parts.append(f"{len(analyzable_groups)} pattern groups analyzed")
        rationale_parts.append(f"consistency_score={consistency_score:.2f}")
        if flags:
            rationale_parts.append(f"flags: {', '.join(flags)}")

        consistency_entries.append({
            "reviewer_id": reviewer_id,
            "total_decision_events_considered": total_events,
            "same_pattern_repeat_count": same_pattern_repeat,
            "same_pattern_inconsistent_count": same_pattern_inconsistent,
            "consistency_score": round(consistency_score, 4),
            "consistency_band": consistency_band,
            "pattern_groups_analyzed": len(analyzable_groups),
            "high_confidence_selected_consistency": round(hc_rate, 4),
            "low_confidence_excluded_consistency": round(lc_rate, 4),
            "override_pattern_consistency": round(override_consistent / max(override_total, 1), 4),
            "annotation_sensitive_consistency": round(annotation_sensitive_consistent / max(annotation_sensitive_total, 1), 4),
            "consistency_rationale": "; ".join(rationale_parts),
            "consistency_flags": flags,
        })

    # Sort deterministically: consistency_score asc, reviewer_id asc.
    consistency_entries.sort(key=lambda c: (c["consistency_score"], c["reviewer_id"]))

    return {
        "reviewer_consistency": consistency_entries,
        "blockers": [],
        "summary_stats": {
            "total_reviewers": len(consistency_entries),
        },
    }
