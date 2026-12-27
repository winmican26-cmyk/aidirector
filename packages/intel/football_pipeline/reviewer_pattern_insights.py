"""
Reviewer Pattern Insights — Batch 100

Deterministic insight generation from analytics + consistency + annotations + action log.
Not ML. Not editorial judgment. Rule-based pattern detection.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_reviewer_pattern_insights(
    reviewer_performance_analytics_summary: dict[str, Any],
    reviewer_decision_consistency_summary: dict[str, Any],
    review_annotations_summary: dict[str, Any],
    review_action_log_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build per-reviewer pattern insights from analytics and consistency data."""
    if config is None:
        config = PipelineConfig()
    if not config.reviewer_pattern_insights_enabled:
        return {
            "reviewer_pattern_insights": [],
            "blockers": [{"reason": "reviewer_pattern_insights_disabled"}],
            "summary_stats": {"total_insights": 0},
        }

    # Build analytics lookup by reviewer.
    analytics_by_reviewer: dict[str, dict[str, Any]] = {}
    for entry in reviewer_performance_analytics_summary.get("reviewer_analytics", []):
        analytics_by_reviewer[entry["reviewer_id"]] = entry

    # Build consistency lookup.
    consistency_by_reviewer: dict[str, dict[str, Any]] = {}
    for entry in reviewer_decision_consistency_summary.get("reviewer_consistency", []):
        consistency_by_reviewer[entry["reviewer_id"]] = entry

    # Build annotations lookup.
    annotations_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_annotations_summary.get("annotation_records", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            annotations_by_key[key] = rec

    # Build action events by reviewer + key.
    events_by_reviewer_key: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for evt in review_action_log_summary.get("action_events", []):
        rid = str(evt.get("reviewer_id") or "unknown")
        key = str(evt.get("representative_candidate_key") or "")
        events_by_reviewer_key.setdefault(rid, {}).setdefault(key, []).append(evt)

    insights: list[dict[str, Any]] = []
    all_reviewer_ids = set(analytics_by_reviewer.keys()) | set(consistency_by_reviewer.keys())

    for reviewer_id in sorted(all_reviewer_ids):
        analytics = analytics_by_reviewer.get(reviewer_id, {})
        consistency = consistency_by_reviewer.get(reviewer_id, {})
        total_events = analytics.get("total_action_events", 0)
        override_rate = analytics.get("override_rate", 0.0)
        rejection_rate = analytics.get("rejection_rate", 0.0)
        confirmation_rate = analytics.get("confirmation_rate", 0.0)
        consistency_score = consistency.get("consistency_score", 0.0)
        consistency_band = consistency.get("consistency_band", "insufficient_data")
        hc_reject = analytics.get("high_confidence_reject_count", 0)
        lc_approve = analytics.get("low_confidence_approve_count", 0)

        # 1. high_override_tendency
        if override_rate > config.reviewer_override_rate_high_threshold:
            insights.append({
                "reviewer_id": reviewer_id,
                "insight_type": "high_override_tendency",
                "insight_severity": "high",
                "insight_title": "High Override Tendency Detected",
                "insight_summary": f"Override rate {override_rate:.2f} exceeds threshold {config.reviewer_override_rate_high_threshold:.2f}.",
                "supporting_metrics": {
                    "override_rate": override_rate,
                    "total_actions": total_events,
                },
                "recommended_follow_up": "Review override decisions for calibration alignment.",
                "pattern_evidence": [f"override_rate={override_rate:.2f}", f"threshold={config.reviewer_override_rate_high_threshold:.2f}"],
            })

        # 2. high_rejection_tendency
        if rejection_rate > config.reviewer_rejection_rate_high_threshold:
            insights.append({
                "reviewer_id": reviewer_id,
                "insight_type": "high_rejection_tendency",
                "insight_severity": "medium",
                "insight_title": "High Rejection Tendency Detected",
                "insight_summary": f"Rejection rate {rejection_rate:.2f} exceeds threshold {config.reviewer_rejection_rate_high_threshold:.2f}.",
                "supporting_metrics": {
                    "rejection_rate": rejection_rate,
                    "total_actions": total_events,
                },
                "recommended_follow_up": "Assess if rejections align with export policy.",
                "pattern_evidence": [f"rejection_rate={rejection_rate:.2f}"],
            })

        # 3. strong_machine_alignment
        if confirmation_rate >= config.reviewer_confirmation_rate_strong_threshold and override_rate < 0.10:
            insights.append({
                "reviewer_id": reviewer_id,
                "insight_type": "strong_machine_alignment",
                "insight_severity": "informational",
                "insight_title": "Strong Machine Alignment",
                "insight_summary": f"Confirmation rate {confirmation_rate:.2f} with low override rate {override_rate:.2f}.",
                "supporting_metrics": {
                    "confirmation_rate": confirmation_rate,
                    "override_rate": override_rate,
                },
                "recommended_follow_up": "No action needed — reviewer aligns with machine decisions.",
                "pattern_evidence": [f"confirmation_rate={confirmation_rate:.2f}"],
            })

        # 4. low_consistency_behavior
        if consistency_score < config.reviewer_consistency_low_threshold and total_events >= config.minimum_events_for_reviewer_profile:
            insights.append({
                "reviewer_id": reviewer_id,
                "insight_type": "low_consistency_behavior",
                "insight_severity": "high",
                "insight_title": "Low Decision Consistency",
                "insight_summary": f"Consistency score {consistency_score:.2f} below threshold {config.reviewer_consistency_low_threshold:.2f}.",
                "supporting_metrics": {
                    "consistency_score": consistency_score,
                    "consistency_band": consistency_band,
                    "total_actions": total_events,
                },
                "recommended_follow_up": "Review decision patterns for inconsistency.",
                "pattern_evidence": [f"consistency_score={consistency_score:.2f}", f"band={consistency_band}"],
            })

        # 5. annotation_sensitive_pattern
        reviewer_events = events_by_reviewer_key.get(reviewer_id, {})
        tag_response_patterns: dict[str, list[str]] = {}
        for key, evts in reviewer_events.items():
            ann = annotations_by_key.get(key, {})
            tags = ann.get("annotation_tags", [])
            for tag in tags:
                decisions = [str(e.get("action_name", "")) for e in evts]
                tag_response_patterns.setdefault(tag, []).extend(decisions)

        for tag, decisions in tag_response_patterns.items():
            approve_ratio = sum(1 for d in decisions if d in ("approve", "override_for_export")) / max(len(decisions), 1)
            reject_ratio = sum(1 for d in decisions if d == "reject") / max(len(decisions), 1)
            if len(decisions) >= 2 and (approve_ratio >= 0.70 or reject_ratio >= 0.70):
                action = "approves" if approve_ratio >= 0.70 else "rejects"
                insights.append({
                    "reviewer_id": reviewer_id,
                    "insight_type": "annotation_sensitive_pattern",
                    "insight_severity": "medium",
                    "insight_title": f"Annotation-Sensitive Pattern: {tag}",
                    "insight_summary": f"Reviewer consistently {action} reels tagged '{tag}' ({len(decisions)} cases).",
                    "supporting_metrics": {
                        "tag": tag,
                        "approve_ratio": round(approve_ratio, 2),
                        "reject_ratio": round(reject_ratio, 2),
                        "case_count": len(decisions),
                    },
                    "recommended_follow_up": f"Verify if strong response to '{tag}' is intentional.",
                    "pattern_evidence": [f"tag={tag}", f"cases={len(decisions)}", f"action={action}"],
                })
                break  # One per reviewer.

        # 6. confidence_threshold_mismatch
        if hc_reject > 0 or lc_approve > 0:
            severity = "high" if hc_reject >= 2 or lc_approve >= 2 else "medium"
            evidence = []
            if hc_reject > 0:
                evidence.append(f"{hc_reject} high-confidence rejects")
            if lc_approve > 0:
                evidence.append(f"{lc_approve} low-confidence approves/overrides")
            insights.append({
                "reviewer_id": reviewer_id,
                "insight_type": "confidence_threshold_mismatch",
                "insight_severity": severity,
                "insight_title": "Confidence Threshold Mismatch",
                "insight_summary": "Reviewer actions contradict confidence signals.",
                "supporting_metrics": {
                    "high_confidence_rejects": hc_reject,
                    "low_confidence_approves": lc_approve,
                },
                "recommended_follow_up": "Review confidence thresholds vs actual decisions.",
                "pattern_evidence": evidence,
            })

        # 7. insufficient_review_volume
        if total_events < config.minimum_events_for_reviewer_profile:
            insights.append({
                "reviewer_id": reviewer_id,
                "insight_type": "insufficient_review_volume",
                "insight_severity": "low",
                "insight_title": "Insufficient Review Volume",
                "insight_summary": f"Only {total_events} events — below minimum {config.minimum_events_for_reviewer_profile}.",
                "supporting_metrics": {
                    "total_events": total_events,
                    "minimum_required": config.minimum_events_for_reviewer_profile,
                },
                "recommended_follow_up": "Await more review actions before pattern analysis.",
                "pattern_evidence": [f"events={total_events}", f"minimum={config.minimum_events_for_reviewer_profile}"],
            })

        # 8. stable_reviewer_profile
        if total_events >= config.minimum_events_for_reviewer_profile:
            concerning = any(
                i["reviewer_id"] == reviewer_id and i["insight_severity"] in ("high",)
                for i in insights
            )
            if not concerning:
                insights.append({
                    "reviewer_id": reviewer_id,
                    "insight_type": "stable_reviewer_profile",
                    "insight_severity": "informational",
                    "insight_title": "Stable Reviewer Profile",
                    "insight_summary": f"Sufficient volume ({total_events} events) with no concerning patterns.",
                    "supporting_metrics": {
                        "total_events": total_events,
                        "consistency_band": consistency_band,
                    },
                    "recommended_follow_up": "No action needed.",
                    "pattern_evidence": [f"events={total_events}", f"consistency={consistency_band}"],
                })

    # Apply max insights cap.
    if config.max_reviewer_pattern_insights_per_run > 0:
        severity_order = {"high": 0, "medium": 1, "low": 2, "informational": 3}
        insights.sort(
            key=lambda i: (
                severity_order.get(i.get("insight_severity", "informational"), 3),
                i["reviewer_id"],
                i["insight_type"],
            )
        )
        insights = insights[:config.max_reviewer_pattern_insights_per_run]

    return {
        "reviewer_pattern_insights": insights,
        "blockers": [],
        "summary_stats": {
            "total_insights": len(insights),
            "high_severity_count": sum(1 for i in insights if i["insight_severity"] == "high"),
            "medium_severity_count": sum(1 for i in insights if i["insight_severity"] == "medium"),
            "low_severity_count": sum(1 for i in insights if i["insight_severity"] == "low"),
            "informational_count": sum(1 for i in insights if i["insight_severity"] == "informational"),
        },
    }
