"""
Delivery Bundle / Platform Profiles / Candidate Publishing Support — Batch RG-7

Creates structured delivery packages per clip with platform profiles,
publish readiness, and candidate-level aggregation.
"""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from typing import Any
from .config import PipelineConfig

# ─── Platform Profiles ───────────────────────────────────────────────
_PLATFORM_PROFILES: dict[str, dict[str, Any]] = {
    "youtube_shorts": {
        "aspect_ratio": "9:16",
        "title_max_length": 60,
        "description_usage": "Short hook description recommended. First 2 lines visible before 'more'.",
        "tag_style": "standard_keywords",
        "publish_notes": "Suitable for Shorts publishing. Use hook-style title. Keep tags under 15.",
        "hashtag_support": True,
        "min_duration_sec": 0,
        "max_duration_sec": 60,
    },
    "tiktok_vertical": {
        "aspect_ratio": "9:16",
        "title_max_length": 100,  # TikTok caption
        "description_usage": "Full caption visible. Hashtags in caption perform well.",
        "tag_style": "inline_hashtags",
        "publish_notes": "Short hook title recommended. First 3 seconds critical. Hashtags in caption.",
        "hashtag_support": True,
        "min_duration_sec": 0,
        "max_duration_sec": 600,
    },
    "instagram_reels": {
        "aspect_ratio": "9:16",
        "title_max_length": 2200,  # Instagram caption
        "description_usage": "Caption supports full text. First 125 chars visible before 'more'.",
        "tag_style": "standard_keywords",
        "publish_notes": "Cover frame matters. Use descriptive caption. Tags as hashtags or keywords.",
        "hashtag_support": True,
        "min_duration_sec": 0,
        "max_duration_sec": 90,
    },
}


def create_delivery_bundle(
    candidate_key: str,
    output_file_path: str,
    title: str,
    description: str,
    tags: list[str],
    publish_readiness_score: float,
    publishing_status: str,
    metadata_safety: dict[str, Any],
    enabled_platforms: list[str] | None = None,
    output_file_exists: bool = True,
    warnings: list[str] | None = None,
    blockers: list[str] | None = None,
    event_type_label: str = "unresolved_or_ambiguous_action",
    caption_mode_label: str = "text_suppressed_for_visual_clarity",
    render_qc_score: float = 0.0,
    render_qc_score_v2: float = 0.0,
    caption_truth_safety_score: float = 0.0,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Create a structured delivery package per clip.

    Includes: output path, title, description, tags, platform profiles,
    publish readiness, warnings/blockers, timestamp.
    """
    if config is None:
        config = PipelineConfig()

    if enabled_platforms is None:
        enabled_platforms = ["youtube_shorts", "tiktok_vertical", "instagram_reels"]

    # Build platform profiles for this clip
    platform_profiles = {}
    for platform in enabled_platforms:
        profile = _PLATFORM_PROFILES.get(platform, {})
        title_safe = len(title) <= profile.get("title_max_length", 60)
        desc_safe = len(description) <= 2200  # Instagram has longest caption
        platform_profiles[platform] = {
            "title_safe": title_safe,
            "description_safe": desc_safe,
            "notes": profile.get("publish_notes", ""),
            "aspect_ratio": profile.get("aspect_ratio", "9:16"),
            "tag_style": profile.get("tag_style", "standard_keywords"),
        }

    bundle_id = f"bundle_{uuid.uuid4().hex[:8]}"

    return {
        "candidate_key": candidate_key,
        "output_file_path": output_file_path,
        "output_file_exists": output_file_exists,
        "publish_readiness_score": round(publish_readiness_score, 4),
        "publishing_status": publishing_status,
        "title_text": title,
        "description_text": description,
        "tag_list": tags,
        "event_type_label": event_type_label,
        "caption_mode_label": caption_mode_label,
        "delivery_bundle_id": bundle_id,
        "platform_profiles": platform_profiles,
        "render_qc_score": round(render_qc_score, 4),
        "render_qc_score_v2": round(render_qc_score_v2, 4),
        "caption_truth_safety_score": round(caption_truth_safety_score, 4),
        "metadata_safety_score": metadata_safety.get("metadata_safety_score", 0.0),
        "metadata_blockers": metadata_safety.get("metadata_blockers", []),
        "metadata_warnings": metadata_safety.get("metadata_warnings", []),
        "render_blockers": blockers or [],
        "render_warnings": warnings or [],
        "delivery_notes": _build_delivery_notes(publishing_status, metadata_safety, blockers or [], config),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def _build_delivery_notes(
    publishing_status: str,
    metadata_safety: dict[str, Any],
    blockers: list[str],
    config: PipelineConfig,
) -> list[str]:
    """Build delivery notes for human review."""
    notes: list[str] = []

    if publishing_status == "publish_ready":
        notes.append("Ready for publishing. No blockers detected.")
    elif publishing_status == "publish_ready_with_warnings":
        warnings = metadata_safety.get("metadata_warnings", [])
        if warnings:
            notes.append(f"Ready with warnings: {'; '.join(warnings)}")
        else:
            notes.append("Ready with minor warnings. Review recommended.")
    elif publishing_status == "needs_manual_review_before_publish":
        notes.append("Requires manual review before publishing. Check metadata safety.")
        if blockers:
            notes.append(f"Blockers: {'; '.join(blockers)}")
    elif publishing_status == "not_publishable":
        notes.append("Not publishable. Missing output file or critical safety issues.")
        if blockers:
            notes.append(f"Blockers: {'; '.join(blockers)}")

    return notes


def build_delivery_manifest(
    delivery_bundles: list[dict[str, Any]],
    *,
    job_id: str = "default_job",
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Create one job-level delivery manifest.

    Includes all publishable bundles, publish-ready clips, manual-review clips,
    not-publishable clips, top publish candidates, and summary stats.
    """
    if config is None:
        config = PipelineConfig()

    # Categorize bundles
    publish_ready = [b for b in delivery_bundles if b["publishing_status"] == "publish_ready"]
    publish_with_warnings = [b for b in delivery_bundles if b["publishing_status"] == "publish_ready_with_warnings"]
    manual_review = [b for b in delivery_bundles if b["publishing_status"] == "needs_manual_review_before_publish"]
    not_publishable = [b for b in delivery_bundles if b["publishing_status"] == "not_publishable"]

    # Top publish candidates sorted by readiness
    all_publishable = publish_ready + publish_with_warnings
    all_publishable.sort(key=lambda b: -b["publish_readiness_score"])
    top_candidates = all_publishable[: config.publish_enabled_platforms is not None and 10 or 10]

    return {
        "job_id": job_id,
        "delivery_manifest_version": config.delivery_manifest_version,
        "total_delivery_bundles": len(delivery_bundles),
        "publish_ready_count": len(publish_ready),
        "publish_ready_with_warnings_count": len(publish_with_warnings),
        "manual_review_count": len(manual_review),
        "not_publishable_count": len(not_publishable),
        "top_publish_candidates": [
            {
                "candidate_key": b["candidate_key"],
                "delivery_bundle_id": b["delivery_bundle_id"],
                "publish_readiness_score": b["publish_readiness_score"],
                "title_text": b["title_text"],
                "publishing_status": b["publishing_status"],
            }
            for b in top_candidates
        ],
        "delivery_bundles": publish_ready + publish_with_warnings,
        "manual_review_bundles": manual_review,
        "not_publishable_bundles": not_publishable,
        "summary_stats": {
            "avg_publish_readiness_score": round(_safe_mean([b["publish_readiness_score"] for b in delivery_bundles]), 4),
            "max_publish_readiness_score": round(max((b["publish_readiness_score"] for b in delivery_bundles), default=0.0), 4),
            "total_tags_generated": sum(len(b.get("tag_list", [])) for b in delivery_bundles),
            "platforms_configured": config.publish_enabled_platforms or list(_PLATFORM_PROFILES.keys()),
        },
    }


def summarize_candidate_publishing_support(
    candidates: list[dict[str, Any]],
    delivery_manifest: dict[str, Any],
    *,
    render_execution_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build candidate-level publishing support.

    Applies candidate hard rules:
    Rule 1: Most outputs require manual review or not publishable → penalty
    Rule 2: At least one clean publish-ready bundle with high safety → boost
    Rule 3: One clip clearly the best publishing asset → top-bundle protection
    Rule 4: Blocked/suppressed/non-rendered clips do not count as publishable
    Rule 5: Warnings-only bundles may support candidate modestly
    """
    if config is None:
        config = PipelineConfig()

    if not config.publishing_layer_affects_candidate_confidence:
        return _disabled_result(candidates, config)

    bundles = delivery_manifest.get("delivery_bundles", [])
    manual_bundles = delivery_manifest.get("manual_review_bundles", [])
    not_pub_bundles = delivery_manifest.get("not_publishable_bundles", [])
    all_bundles = bundles + manual_bundles + not_pub_bundles

    if not all_bundles:
        return _no_evidence_result(candidates, config)

    has_linking = any(str(b.get("candidate_key", "")) for b in all_bundles)

    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [b for b in all_bundles if str(b.get("candidate_key", "")) == ck]
        else:
            ce = list(all_bundles)

        result = _compute_candidate_publishing(candidate, ce, render_execution_summary or {}, config)
        results.append(result)

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_publish_ready_bundles": sum(
                1 for r in results if r["publish_ready_ratio"] > 0),
            "boosted": boosted,
            "unchanged": unchanged,
            "penalized": penalized,
        },
        "config_used": {
            "publishing_layer_affects_candidate_confidence": config.publishing_layer_affects_candidate_confidence,
            "publishing_boost_cap": config.publishing_boost_cap,
            "publishing_penalty_cap": config.publishing_penalty_cap,
            "publish_ready_threshold": config.publish_ready_threshold,
            "publish_manual_review_threshold": config.publish_manual_review_threshold,
        },
        "blockers": [],
    }


def _compute_candidate_publishing(
    candidate: dict[str, Any],
    bundles: list[dict[str, Any]],
    render_exec_summary: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute candidate-level publishing support."""
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig_conf = _extract_confidence(candidate)

    if not bundles:
        return {
            "representative_candidate_key": ck,
            "representative_candidate_label": cl,
            "average_publish_readiness_score": 0.0,
            "top_publish_readiness_score": 0.0,
            "publish_ready_ratio": 0.0,
            "manual_review_ratio": 1.0,
            "not_publishable_ratio": 0.0,
            "publishing_confidence_adjustment": 0.0,
            "render_execution_aware_candidate_confidence_before_publish": round(orig_conf, 4),
            "publishing_aware_candidate_confidence": round(orig_conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "publishing_rationale": f"Candidate {ck}: no publishing bundles.",
        }

    total = max(len(bundles), 1)
    readiness_scores = [b.get("publish_readiness_score", 0.0) for b in bundles]
    avg_readiness = _safe_mean(readiness_scores)
    top_readiness = max(readiness_scores) if readiness_scores else 0.0

    # Status ratios
    ready_count = sum(1 for b in bundles if b.get("publishing_status") == "publish_ready")
    manual_count = sum(1 for b in bundles if b.get("publishing_status") == "needs_manual_review_before_publish")
    not_pub_count = sum(1 for b in bundles if b.get("publishing_status") == "not_publishable")

    ready_ratio = ready_count / total
    manual_ratio = manual_count / total
    not_pub_ratio = not_pub_count / total

    # Metadata safety consistency
    safety_scores = [b.get("metadata_safety_score", 0.0) for b in bundles]
    metadata_consistency = max(0.0, 1.0 - _std_dev(safety_scores)) if len(safety_scores) > 1 else 0.7

    # Candidate publish support score
    candidate_publish_support = _clamp(
        0.30 * avg_readiness +
        0.20 * top_readiness +
        0.20 * ready_ratio +
        0.10 * (1.0 - manual_ratio) +
        0.10 * (1.0 - not_pub_ratio) +
        0.10 * metadata_consistency
    )

    # ── Candidate Hard Rules ─────────────────────────────────────────────

    # Rule 1: Most outputs require manual review or not publishable → penalty
    rule1_penalty = (manual_ratio + not_pub_ratio) > 0.50

    # Rule 2: At least one clean publish-ready bundle with high safety → boost
    has_clean_bundle = any(
        b.get("publishing_status") == "publish_ready"
        and b.get("publish_readiness_score", 0.0) >= config.publish_ready_threshold
        and b.get("metadata_safety_score", 0.0) >= config.publish_metadata_safety_threshold
        for b in bundles
    )

    # Rule 3: One clip clearly the best publishing asset → top-bundle protection
    has_top_bundle = ready_count == 1 and top_readiness >= config.publish_ready_threshold

    # Rule 4: Blocked/suppressed don't count (already excluded by not counting in ready_ratio)

    # Rule 5: Warnings-only may support modestly
    warnings_only_count = sum(1 for b in bundles if b.get("publishing_status") == "publish_ready_with_warnings")
    warnings_only = warnings_only_count == total and ready_count == 0

    # ── Confidence adjustment ────────────────────────────────────────────
    adjustment = 0.0

    if rule1_penalty and not has_clean_bundle:
        penalty_strength = (manual_ratio + not_pub_ratio - 0.50) * 2.0
        adjustment = -config.publishing_penalty_cap * penalty_strength
    elif has_clean_bundle and candidate_publish_support >= 0.50:
        adjustment = config.publishing_boost_cap * candidate_publish_support
    elif has_top_bundle:
        adjustment = config.publishing_boost_cap * 0.5
    elif warnings_only:
        adjustment = config.publishing_boost_cap * 0.2
    elif candidate_publish_support >= config.publish_ready_threshold:
        adjustment = config.publishing_boost_cap * 0.3
    elif candidate_publish_support < config.publish_manual_review_threshold:
        adjustment = -config.publishing_penalty_cap * 0.5

    adjustment = round(_clamp(adjustment, -config.publishing_penalty_cap,
                              config.publishing_boost_cap), 4)

    new_conf = _clamp(orig_conf + adjustment)

    if adjustment > 0.001:
        status_impact = "boosted"
        downstream = "re_ranked_with_higher_publish_priority"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream = "re_ranked_lower_due_to_publish_readiness"
    else:
        status_impact = "unchanged"
        downstream = "none"

    rationale_parts = [
        f"Candidate {ck}: {len(bundles)} bundle(s), avg_readiness={avg_readiness:.3f}, "
        f"top_readiness={top_readiness:.3f}, publish_ratio={ready_ratio:.2f}, "
        f"support_score={candidate_publish_support:.3f}",
    ]
    if rule1_penalty:
        rationale_parts.append(f"Rule 1: high manual-review/not-publishable rate → penalty")
    if has_clean_bundle:
        rationale_parts.append("Rule 2: clean publish-ready bundle → boost eligible")
    if has_top_bundle:
        rationale_parts.append("Rule 3: top publishing asset → bundle protection")
    if warnings_only:
        rationale_parts.append("Rule 5: warnings-only bundles → modest support")
    if adjustment > 0:
        rationale_parts.append(f"Boost +{adjustment:.4f}")
    elif adjustment < 0:
        rationale_parts.append(f"Penalty {adjustment:.4f}")
    else:
        rationale_parts.append("Neutral publishing support")
    rationale_parts.append(f"Confidence: {orig_conf:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck,
        "representative_candidate_label": cl,
        "average_publish_readiness_score": round(avg_readiness, 4),
        "top_publish_readiness_score": round(top_readiness, 4),
        "publish_ready_ratio": round(ready_ratio, 4),
        "manual_review_ratio": round(manual_ratio, 4),
        "not_publishable_ratio": round(not_pub_ratio, 4),
        "publishing_confidence_adjustment": adjustment,
        "render_execution_aware_candidate_confidence_before_publish": round(orig_conf, 4),
        "publishing_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream,
        "publishing_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_publish_readiness_score": 0.0, "top_publish_readiness_score": 0.0,
            "publish_ready_ratio": 0.0, "manual_review_ratio": 1.0, "not_publishable_ratio": 0.0,
            "publishing_confidence_adjustment": 0.0,
            "render_execution_aware_candidate_confidence_before_publish": round(conf, 4),
            "publishing_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "publishing_rationale": f"Candidate {k}: publishing layer disabled.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_publish_ready_bundles": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"publishing_layer_affects_candidate_confidence": False},
        "blockers": [{"reason": "publishing_layer_disabled"}],
    }


def _no_evidence_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_publish_readiness_score": 0.0, "top_publish_readiness_score": 0.0,
            "publish_ready_ratio": 0.0, "manual_review_ratio": 1.0, "not_publishable_ratio": 0.0,
            "publishing_confidence_adjustment": 0.0,
            "render_execution_aware_candidate_confidence_before_publish": round(conf, 4),
            "publishing_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "publishing_rationale": f"Candidate {k}: no publishing bundles.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_publish_ready_bundles": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"publishing_layer_affects_candidate_confidence": True},
        "blockers": [{"reason": "no_publishing_bundles"}],
    }


def _extract_confidence(c: dict) -> float:
    for k in ("publishing_aware_candidate_confidence", "render_execution_aware_candidate_confidence",
              "caption_aware_candidate_confidence", "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _std_dev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = _safe_mean(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))
