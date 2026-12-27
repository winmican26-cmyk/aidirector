"""
Distribution Planning - Batch RG-10

Builds a deterministic next-post queue on top of RG-7 delivery bundles and
RG-8 publishing history.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig
from .metadata_variants import build_metadata_variants_summary

DISTRIBUTION_STATUSES = [
    "ready_for_distribution",
    "ready_for_distribution_with_warnings",
    "held_for_rotation",
    "held_for_quality",
    "already_distributed",
    "blocked_from_distribution",
]

_EVENT_VALUE_SCORES = {
    "likely_dribble_breakthrough": 0.82,
    "likely_shot_like_action": 0.84,
    "likely_scramble_box_action": 0.72,
    "likely_cutback_or_final_pass": 0.68,
    "likely_cross_like_delivery": 0.65,
    "likely_save_like_aftermath": 0.74,
    "likely_clearance_or_reset_touch": 0.40,
    "unresolved_or_ambiguous_action": 0.35,
}


def build_distribution_plan(
    delivery_manifest: dict[str, Any],
    *,
    publishing_history: dict[str, Any] | None = None,
    metadata_variants_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build a job-level RG-10 distribution manifest."""
    if config is None:
        config = PipelineConfig()

    if not config.distribution_planning_enabled:
        return _disabled_result(config)

    bundles = _collect_manifest_bundles(delivery_manifest)
    if not bundles:
        return _empty_result(config)

    publish_entries = list((publishing_history or {}).get("publishing_history_entries", []))
    metadata_summary = metadata_variants_summary or build_metadata_variants_summary(delivery_manifest, config=config)
    metadata_map = {
        (str(item.get("candidate_key") or ""), str(item.get("delivery_bundle_id") or "")): item
        for item in metadata_summary.get("metadata_variant_sets", [])
    }

    preliminary_entries: list[dict[str, Any]] = []
    title_pattern_counts: dict[str, int] = {}
    event_type_counts: dict[str, int] = {}

    for bundle in bundles:
        entry = _build_preliminary_entry(
            bundle,
            delivery_manifest=delivery_manifest,
            publish_entries=publish_entries,
            metadata_variants=metadata_map.get(
                (str(bundle.get("candidate_key") or ""), str(bundle.get("delivery_bundle_id") or ""))
            ),
            config=config,
        )
        preliminary_entries.append(entry)
        title_pattern = _title_pattern(entry.get("selected_title_variant"))
        if title_pattern:
            title_pattern_counts[title_pattern] = title_pattern_counts.get(title_pattern, 0) + 1
        event_type = str(entry.get("event_type_label") or "")
        event_type_counts[event_type] = event_type_counts.get(event_type, 0) + 1

    adjusted_entries = _apply_anti_repetition(
        preliminary_entries,
        publish_entries=publish_entries,
        title_pattern_counts=title_pattern_counts,
        event_type_counts=event_type_counts,
        config=config,
    )

    ready_entries = [
        entry
        for entry in adjusted_entries
        if entry["distribution_status"] in {"ready_for_distribution", "ready_for_distribution_with_warnings"}
    ]
    ready_entries.sort(
        key=lambda item: (
            -float(item.get("distribution_priority_score", 0.0) or 0.0),
            str(item.get("candidate_key") or ""),
        )
    )
    _assign_slots(ready_entries)

    held_entries = [
        entry for entry in adjusted_entries if entry["distribution_status"] in {"held_for_rotation", "held_for_quality"}
    ]
    blocked_entries = [entry for entry in adjusted_entries if entry["distribution_status"] == "blocked_from_distribution"]
    already_distributed_entries = [
        entry for entry in adjusted_entries if entry["distribution_status"] == "already_distributed"
    ]

    all_entries = ready_entries + held_entries + already_distributed_entries + blocked_entries
    top_candidates = ready_entries[: max(0, int(config.max_distribution_queued_entries))]
    candidate_support = _build_candidate_distribution_support(all_entries)

    return {
        "distribution_manifest_version": config.distribution_manifest_version,
        "total_entries": len(all_entries),
        "ready_for_distribution_count": sum(
            1 for item in all_entries if item["distribution_status"] == "ready_for_distribution"
        ),
        "ready_for_distribution_with_warnings_count": sum(
            1 for item in all_entries if item["distribution_status"] == "ready_for_distribution_with_warnings"
        ),
        "held_for_rotation_count": sum(1 for item in all_entries if item["distribution_status"] == "held_for_rotation"),
        "held_for_quality_count": sum(1 for item in all_entries if item["distribution_status"] == "held_for_quality"),
        "already_distributed_count": sum(
            1 for item in all_entries if item["distribution_status"] == "already_distributed"
        ),
        "blocked_from_distribution_count": sum(
            1 for item in all_entries if item["distribution_status"] == "blocked_from_distribution"
        ),
        "top_distribution_candidates": top_candidates,
        "distribution_entries": all_entries,
        "held_entries": held_entries,
        "candidate_distribution_support": candidate_support,
        "summary_stats": {
            "avg_distribution_priority_score": round(_safe_mean(
                [float(item.get("distribution_priority_score", 0.0) or 0.0) for item in all_entries]
            ), 4),
            "max_distribution_priority_score": round(max(
                (float(item.get("distribution_priority_score", 0.0) or 0.0) for item in all_entries),
                default=0.0,
            ), 4),
            "platform_target_counts": _count_platform_targets(all_entries),
            "penalty_counts": _count_penalties(all_entries),
        },
        "blockers": [],
        "honest_limits": (
            "This is not guaranteed growth optimization. "
            "This is not trend prediction. "
            "This is not full multi-platform automation. "
            "It uses safe metadata variation, queueing, and repetition control to improve distribution workflow. "
            "It improves posting strategy without claiming virality."
        ),
    }


def _build_preliminary_entry(
    bundle: dict[str, Any],
    *,
    delivery_manifest: dict[str, Any],
    publish_entries: list[dict[str, Any]],
    metadata_variants: dict[str, Any] | None,
    config: PipelineConfig,
) -> dict[str, Any]:
    candidate_key = str(bundle.get("candidate_key") or "")
    bundle_id = str(bundle.get("delivery_bundle_id") or "")
    publishing_status = str(bundle.get("publishing_status") or "not_publishable")
    event_type = str(bundle.get("event_type_label") or "unresolved_or_ambiguous_action")
    publish_readiness = float(bundle.get("publish_readiness_score", 0.0) or 0.0)
    render_qc = float(bundle.get("render_qc_score_v2", bundle.get("render_qc_score", publish_readiness)) or publish_readiness)
    metadata_safety = float(bundle.get("metadata_safety_score", 0.0) or 0.0)
    freshness = _compute_freshness_score(candidate_key, bundle_id, publish_entries)
    platform_targets = _recommend_platform_targets(bundle, config=config)
    platform_fit = _compute_platform_fit_score(event_type, render_qc, metadata_safety, platform_targets)

    variants = metadata_variants or {}
    title_variants = list(variants.get("title_variants", [])) or [str(bundle.get("title_text") or "BIG MOMENT")]
    description_variants = list(variants.get("description_variants", [])) or [str(bundle.get("description_text") or "")]
    tag_variants = list(variants.get("tag_variants", [])) or [list(bundle.get("tag_list", []))]
    variant_quality = float(variants.get("metadata_variant_quality_score", metadata_safety) or metadata_safety)

    distribution_blockers: list[str] = []
    distribution_warnings: list[str] = []
    penalties: dict[str, float] = {
        "repetition_penalty": 0.0,
        "stale_metadata_penalty": max(0.0, 0.20 - variant_quality) if variant_quality < 0.20 else 0.0,
        "low_quality_penalty": max(0.0, config.quality_hold_threshold - publish_readiness),
        "already_distributed_penalty": 0.0,
        "weak_platform_fit_penalty": max(0.0, 0.40 - platform_fit) if platform_fit < 0.40 else 0.0,
        "unsafe_distribution_penalty": 0.0,
    }

    if publishing_status not in {"publish_ready", "publish_ready_with_warnings"}:
        distribution_blockers.append("bundle_not_publish_ready")
        status = "blocked_from_distribution"
    elif bundle.get("metadata_blockers") or bundle.get("render_blockers") or not bundle.get("output_file_exists", False):
        distribution_blockers.append("unsafe_or_missing_bundle_output")
        penalties["unsafe_distribution_penalty"] = 1.0
        status = "blocked_from_distribution"
    elif _is_already_distributed(candidate_key, bundle_id, publish_entries):
        penalties["already_distributed_penalty"] = min(1.0, config.already_distributed_penalty_cap)
        status = "already_distributed"
    elif publish_readiness < config.quality_hold_threshold or render_qc < config.quality_hold_threshold:
        status = "held_for_quality"
    elif publishing_status == "publish_ready_with_warnings":
        distribution_warnings.append("publish_ready_bundle_has_warnings")
        status = "ready_for_distribution_with_warnings"
    else:
        status = "ready_for_distribution"

    if metadata_safety < config.publish_metadata_safety_threshold:
        distribution_warnings.append("metadata_safety_below_preferred_threshold")
    if variant_quality < 0.35:
        distribution_warnings.append("metadata_variants_are_limited")
    if platform_fit < 0.45:
        distribution_warnings.append("weak_platform_fit")

    raw_support = _clamp(
        0.30 * publish_readiness
        + 0.20 * render_qc
        + 0.15 * metadata_safety
        + config.freshness_weighting * freshness
        + max(0.0, 0.25 - config.freshness_weighting) * (1.0 - penalties["repetition_penalty"])
        + 0.10 * platform_fit
    )
    total_penalty = sum(float(value or 0.0) for value in penalties.values())
    priority = _clamp(min(publish_readiness, raw_support) - min(0.65, total_penalty * 0.35))

    return {
        "candidate_key": candidate_key,
        "delivery_bundle_id": bundle_id,
        "distribution_entry_id": f"dist_{candidate_key}_{bundle_id[-6:] or 'entry'}",
        "distribution_priority_score": round(priority, 4),
        "distribution_status": status,
        "recommended_publish_slot": "hold",
        "scheduled_time": None,
        "recommended_platform_targets": platform_targets,
        "selected_title_variant": title_variants[0],
        "selected_description_variant": description_variants[0],
        "selected_tag_variant": tag_variants[0] if tag_variants else [],
        "distribution_blockers": distribution_blockers,
        "distribution_warnings": _dedupe_preserve_order(distribution_warnings),
        "distribution_penalties": {key: round(value, 4) for key, value in penalties.items()},
        "distribution_rationale": (
            f"High-level support built from publish readiness={publish_readiness:.3f}, "
            f"render_qc={render_qc:.3f}, metadata_safety={metadata_safety:.3f}, "
            f"freshness={freshness:.3f}, platform_fit={platform_fit:.3f}."
        ),
        "event_type_label": event_type,
        "publish_readiness_score": round(publish_readiness, 4),
        "render_qc_score": round(render_qc, 4),
        "metadata_safety_score": round(metadata_safety, 4),
        "freshness_score": round(freshness, 4),
        "distribution_repeat_risk_score": 0.0,
        "distribution_variant_quality_score": round(variant_quality, 4),
        "platform_fit_score": round(platform_fit, 4),
        "job_id": str(delivery_manifest.get("job_id") or "default_job"),
        "metadata_variants": variants,
    }


def _apply_anti_repetition(
    entries: list[dict[str, Any]],
    *,
    publish_entries: list[dict[str, Any]],
    title_pattern_counts: dict[str, int],
    event_type_counts: dict[str, int],
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    if not config.anti_repetition_enabled:
        return entries

    recent_history = publish_entries[-max(1, int(config.repetition_lookback_window)) :]
    selected_title_patterns: list[str] = []
    selected_event_types: list[str] = []
    selected_job_ids: list[str] = []

    ready_pool = [
        item for item in entries if item["distribution_status"] in {"ready_for_distribution", "ready_for_distribution_with_warnings"}
    ]
    non_ready = [item for item in entries if item not in ready_pool]
    ordered_ready: list[dict[str, Any]] = []

    while ready_pool:
        best_item = None
        best_score = -1.0
        for item in ready_pool:
            repeat_penalty = _compute_repetition_penalty(
                item,
                recent_history=recent_history,
                selected_title_patterns=selected_title_patterns,
                selected_event_types=selected_event_types,
                selected_job_ids=selected_job_ids,
                title_pattern_counts=title_pattern_counts,
                event_type_counts=event_type_counts,
            )
            adjusted = _clamp(float(item.get("distribution_priority_score", 0.0) or 0.0) - repeat_penalty)
            if adjusted > best_score:
                best_item = item
                best_score = adjusted
        assert best_item is not None
        best_item["distribution_penalties"]["repetition_penalty"] = round(
            float(best_item["distribution_priority_score"]) - best_score, 4
        )
        best_item["distribution_priority_score"] = round(best_score, 4)
        best_item["distribution_repeat_risk_score"] = round(
            _clamp(float(best_item["distribution_penalties"]["repetition_penalty"]) / 0.35), 4
        )

        if best_item["distribution_repeat_risk_score"] >= config.rotation_hold_threshold:
            best_item["distribution_status"] = "held_for_rotation"
            best_item["recommended_publish_slot"] = "hold_for_rotation"
            best_item["distribution_warnings"] = _dedupe_preserve_order(
                list(best_item.get("distribution_warnings", [])) + ["high_repetition_risk"]
            )
            best_item["distribution_rationale"] += " Held for rotation due to repetition risk."
            non_ready.append(best_item)
        else:
            if best_item["distribution_repeat_risk_score"] >= max(0.15, config.rotation_hold_threshold * 0.6):
                best_item["distribution_status"] = "ready_for_distribution_with_warnings"
                best_item["distribution_warnings"] = _dedupe_preserve_order(
                    list(best_item.get("distribution_warnings", [])) + ["moderate_repetition_risk"]
                )
            ordered_ready.append(best_item)
            selected_title_patterns.append(_title_pattern(best_item.get("selected_title_variant")))
            selected_event_types.append(str(best_item.get("event_type_label") or ""))
            selected_job_ids.append(str(best_item.get("job_id") or ""))
        ready_pool.remove(best_item)

    return ordered_ready + non_ready


def _assign_slots(ready_entries: list[dict[str, Any]]) -> None:
    for idx, entry in enumerate(ready_entries):
        entry["recommended_publish_slot"] = "next_available" if idx == 0 else f"delayed_slot_{idx}"
        entry["scheduled_time"] = None
        entry["slot_reason"] = (
            "Immediate post recommendation." if idx == 0 else "Delayed to preserve variation and avoid flooding."
        )


def _build_candidate_distribution_support(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_candidate: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        by_candidate.setdefault(str(entry.get("candidate_key") or ""), []).append(entry)
    results: list[dict[str, Any]] = []
    for candidate_key, candidate_entries in by_candidate.items():
        top = max(candidate_entries, key=lambda item: float(item.get("distribution_priority_score", 0.0) or 0.0))
        freshness = max(float(item.get("freshness_score", 0.0) or 0.0) for item in candidate_entries)
        repeat_risk = max(float(item.get("distribution_repeat_risk_score", 0.0) or 0.0) for item in candidate_entries)
        variant_quality = max(float(item.get("distribution_variant_quality_score", 0.0) or 0.0) for item in candidate_entries)
        results.append({
            "candidate_key": candidate_key,
            "distribution_attempt_count": len(candidate_entries),
            "distribution_priority_score": round(float(top.get("distribution_priority_score", 0.0) or 0.0), 4),
            "distribution_freshness_score": round(freshness, 4),
            "distribution_repeat_risk_score": round(repeat_risk, 4),
            "distribution_variant_quality_score": round(variant_quality, 4),
            "distribution_status": str(top.get("distribution_status") or "blocked_from_distribution"),
            "distribution_rationale": (
                f"Candidate {candidate_key} surfaced with top priority "
                f"{float(top.get('distribution_priority_score', 0.0) or 0.0):.3f} "
                f"and repeat risk {repeat_risk:.3f}."
            ),
        })
    results.sort(key=lambda item: (-float(item.get("distribution_priority_score", 0.0) or 0.0), item["candidate_key"]))
    return results


def _collect_manifest_bundles(delivery_manifest: dict[str, Any]) -> list[dict[str, Any]]:
    bundles: list[dict[str, Any]] = []
    for key in ("delivery_bundles", "manual_review_bundles", "not_publishable_bundles"):
        bundles.extend(list(delivery_manifest.get(key, [])))
    return bundles


def _recommend_platform_targets(bundle: dict[str, Any], *, config: PipelineConfig) -> list[str]:
    event_type = str(bundle.get("event_type_label") or "unresolved_or_ambiguous_action")
    readiness = float(bundle.get("publish_readiness_score", 0.0) or 0.0)
    metadata_safety = float(bundle.get("metadata_safety_score", 0.0) or 0.0)
    render_qc = float(bundle.get("render_qc_score_v2", bundle.get("render_qc_score", readiness)) or readiness)
    defaults = list(config.distribution_platform_target_defaults or ["youtube_shorts", "tiktok_vertical", "instagram_reels"])
    if not config.platform_targeting_enabled:
        return defaults
    if readiness < config.quality_hold_threshold or render_qc < config.quality_hold_threshold:
        return ["youtube_shorts"]
    if metadata_safety < config.publish_metadata_safety_threshold:
        return ["youtube_shorts"]
    if event_type in {"likely_dribble_breakthrough", "likely_shot_like_action", "likely_save_like_aftermath"}:
        return ["youtube_shorts", "tiktok_vertical", "instagram_reels"]
    if event_type in {"likely_cutback_or_final_pass", "likely_cross_like_delivery", "likely_scramble_box_action"}:
        return ["youtube_shorts", "instagram_reels"]
    return defaults


def _compute_platform_fit_score(
    event_type: str,
    render_qc: float,
    metadata_safety: float,
    platform_targets: list[str],
) -> float:
    platform_bonus = min(1.0, len(platform_targets) / 3.0)
    event_bonus = 0.15 if event_type in {"likely_dribble_breakthrough", "likely_shot_like_action"} else 0.0
    return _clamp(0.45 * render_qc + 0.35 * metadata_safety + 0.20 * platform_bonus + event_bonus)


def _compute_freshness_score(candidate_key: str, bundle_id: str, publish_entries: list[dict[str, Any]]) -> float:
    matching = [
        item
        for item in publish_entries
        if str(item.get("candidate_key") or "") == candidate_key
        or str(item.get("delivery_bundle_id") or "") == bundle_id
    ]
    if not matching:
        return 1.0
    return _clamp(1.0 - min(1.0, len(matching) * 0.35))


def _compute_repetition_penalty(
    entry: dict[str, Any],
    *,
    recent_history: list[dict[str, Any]],
    selected_title_patterns: list[str],
    selected_event_types: list[str],
    selected_job_ids: list[str],
    title_pattern_counts: dict[str, int],
    event_type_counts: dict[str, int],
) -> float:
    title_pattern = _title_pattern(entry.get("selected_title_variant"))
    event_type = str(entry.get("event_type_label") or "")
    job_id = str(entry.get("job_id") or "")
    history_same_title = sum(
        1
        for item in recent_history
        if _title_pattern(item.get("platform_response_summary", {}).get("title") or "") == title_pattern
    )
    queue_same_event = selected_event_types.count(event_type)
    queue_same_title = selected_title_patterns.count(title_pattern)
    queue_same_job = selected_job_ids.count(job_id)

    penalty = 0.0
    penalty += min(0.22, 0.07 * queue_same_event)
    penalty += min(0.16, 0.06 * (queue_same_title + history_same_title))
    penalty += min(0.14, 0.05 * queue_same_job)
    if title_pattern_counts.get(title_pattern, 0) > 1:
        penalty += 0.05
    if event_type_counts.get(event_type, 0) > 2:
        penalty += 0.05
    if title_pattern in {"BIG", "WHAT", "UNREAL"}:
        penalty += 0.03
    return _clamp(penalty, 0.0, 0.35)


def _is_already_distributed(candidate_key: str, bundle_id: str, publish_entries: list[dict[str, Any]]) -> bool:
    for item in publish_entries:
        if str(item.get("candidate_key") or "") != candidate_key:
            continue
        if str(item.get("delivery_bundle_id") or "") != bundle_id:
            continue
        if str(item.get("upload_status") or "") in {"uploaded_successfully", "uploaded_with_warnings"}:
            return True
    return False


def _title_pattern(title: str | None) -> str:
    words = str(title or "").strip().upper().split()
    return words[0] if words else ""


def _count_platform_targets(entries: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in entries:
        for target in entry.get("recommended_platform_targets", []):
            counts[target] = counts.get(target, 0) + 1
    return counts


def _count_penalties(entries: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in entries:
        for name, value in (entry.get("distribution_penalties") or {}).items():
            if float(value or 0.0) > 0:
                counts[name] = counts.get(name, 0) + 1
    return counts


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = str(item or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(str(item).strip())
    return result


def _safe_mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _disabled_result(config: PipelineConfig) -> dict[str, Any]:
    return {
        "distribution_manifest_version": config.distribution_manifest_version,
        "total_entries": 0,
        "ready_for_distribution_count": 0,
        "ready_for_distribution_with_warnings_count": 0,
        "held_for_rotation_count": 0,
        "held_for_quality_count": 0,
        "already_distributed_count": 0,
        "blocked_from_distribution_count": 0,
        "top_distribution_candidates": [],
        "distribution_entries": [],
        "held_entries": [],
        "candidate_distribution_support": [],
        "summary_stats": {},
        "blockers": [{"reason": "distribution_planning_disabled"}],
        "honest_limits": "Distribution planning is disabled.",
    }


def _empty_result(config: PipelineConfig) -> dict[str, Any]:
    result = _disabled_result(config)
    result["blockers"] = [{"reason": "no_delivery_bundles_available"}]
    result["honest_limits"] = (
        "This is not guaranteed growth optimization. "
        "No distribution queue was built because no delivery bundles were available."
    )
    return result
