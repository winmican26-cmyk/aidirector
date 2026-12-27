"""
Publish Readiness Scoring — Batch RG-7 (Component E-H)

Computes publish readiness scores, assigns publishing statuses, and
builds the final delivery manifest.
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig
from .publishing_metadata import generate_title, generate_description, generate_tags, check_metadata_safety
from .delivery_bundle import create_delivery_bundle, build_delivery_manifest


def build_publishing_package(
    final_export_manifest: dict[str, Any],
    *,
    render_output_registry: dict[str, Any] | None = None,
    caption_generation_summary: dict[str, Any] | None = None,
    event_typing_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build the full publishing package for a job.

    Consumes RG-3 export manifest, RG-4 render outputs, RG-5 QC, RG-2 captions.
    Produces delivery bundles with titles, descriptions, tags, platform profiles,
    and publish readiness scores.
    """
    if config is None:
        config = PipelineConfig()

    if not config.publishing_layer_enabled:
        return _disabled_result(final_export_manifest, config)

    # Prefer RG-4 registry entries when available since they carry real
    # output paths and execution statuses. Fall back to the legacy manifest
    # shape for older callers.
    registry_entries = list((render_output_registry or {}).get("output_registry_entries", []))
    if registry_entries:
        all_outputs = registry_entries
    else:
        render_plans = final_export_manifest.get("render_plans", [])
        failed_outputs = final_export_manifest.get("failed_outputs", [])
        all_outputs = render_plans + failed_outputs

    if not all_outputs:
        return _empty_result(config)

    # Build lookups
    caption_map = _build_caption_map(caption_generation_summary)
    event_type_map = _build_event_type_map(event_typing_summary)
    delivery_bundles: list[dict[str, Any]] = []

    for output in all_outputs:
        candidate_key = output.get("candidate_key", "unknown")
        output_file_path = output.get("output_file_path", "")
        output_exists = output.get("output_file_exists", False)

        # Get upstream context
        caption_data = caption_map.get(candidate_key, {})
        event_type_label = event_type_map.get(candidate_key, "unresolved_or_ambiguous_action")

        truth_safety = float(caption_data.get("caption_truth_safety_score", 0.5) or 0.5)
        caption_text = caption_data.get("primary_caption_text", "")
        caption_style = caption_data.get("caption_style_label", "minimal_clean")
        caption_mode = caption_data.get("caption_mode_label", "text_suppressed_for_visual_clarity")
        render_qc = float(output.get("render_qc_score", 0.5) or 0.5)
        render_qc_v2 = float(output.get("render_qc_score_v2", render_qc) or render_qc)
        render_warnings = output.get("render_warnings", [])
        render_blockers = output.get("render_blockers", [])
        exec_status = output.get("render_execution_status", "render_failed")

        # Hard Rule 1: No publish-ready without valid output file
        if not output_exists:
            bundle = _build_not_publishable_bundle(
                candidate_key, output_file_path, exec_status, render_blockers, config)
            delivery_bundles.append(bundle)
            continue

        # Hard Rule 3: Suppressed/blocked clips must not become publishable
        if exec_status in ("render_skipped_blocked", "render_skipped_suppressed"):
            bundle = _build_not_publishable_bundle(
                candidate_key, output_file_path, exec_status, render_blockers, config)
            delivery_bundles.append(bundle)
            continue

        # Generate metadata
        title = generate_title(event_type_label, caption_text, caption_style, truth_safety, config)
        description = generate_description(
            event_type_label, caption_style,
            output.get("crop_strategy", "fallback_stable_crop"),
            output.get("composition_strategy", "fallback_safe_composition"),
            truth_safety, config=config)
        tags = generate_tags(event_type_label, caption_style, caption_text, config)

        # Check metadata safety
        metadata_safety = check_metadata_safety(
            title, description, event_type_label, truth_safety, render_qc_v2, caption_mode, config)

        # Compute publish readiness score
        readiness_score = _compute_publish_readiness_score(
            render_qc=render_qc_v2,
            truth_safety=truth_safety,
            metadata_safety_score=metadata_safety["metadata_safety_score"],
            output_exists=output_exists,
            blockers=render_blockers + metadata_safety.get("metadata_blockers", []),
            warnings=render_warnings + metadata_safety.get("metadata_warnings", []),
            config=config,
        )

        # Determine publishing status
        publishing_status = _determine_publishing_status(
            readiness_score, metadata_safety, output_exists,
            render_blockers, exec_status, config)

        # Hard Rule 4: Low-truth clips degrade to manual review
        if truth_safety < config.publish_manual_review_threshold and publishing_status == "publish_ready":
            publishing_status = "needs_manual_review_before_publish"

        # Hard Rule 5: Keep non-publishable clips visible in manifest
        # (handled by status assignment above)

        # Create delivery bundle
        bundle = create_delivery_bundle(
            candidate_key=candidate_key,
            output_file_path=output_file_path,
            title=title,
            description=description,
            tags=tags,
            publish_readiness_score=readiness_score,
            publishing_status=publishing_status,
            metadata_safety=metadata_safety,
            enabled_platforms=config.publish_enabled_platforms,
            output_file_exists=output_exists,
            warnings=render_warnings,
            blockers=render_blockers,
            event_type_label=event_type_label,
            caption_mode_label=caption_mode,
            render_qc_score=render_qc,
            render_qc_score_v2=render_qc_v2,
            caption_truth_safety_score=truth_safety,
            config=config,
        )

        delivery_bundles.append(bundle)

    # Build delivery manifest
    manifest = build_delivery_manifest(
        delivery_bundles,
        job_id=final_export_manifest.get("job_id", "default_job"),
        config=config,
    )

    return {
        "delivery_bundles": delivery_bundles,
        "manifest": manifest,
        "summary": manifest.get("summary_stats", {}),
        "config_used": {
            "publishing_layer_enabled": config.publishing_layer_enabled,
            "publish_ready_threshold": config.publish_ready_threshold,
            "publish_warning_threshold": config.publish_warning_threshold,
            "publish_manual_review_threshold": config.publish_manual_review_threshold,
            "publish_metadata_safety_threshold": config.publish_metadata_safety_threshold,
            "publish_max_tag_count": config.publish_max_tag_count,
            "publish_max_title_length": config.publish_max_title_length,
            "publish_enabled_platforms": config.publish_enabled_platforms or ["youtube_shorts", "tiktok_vertical", "instagram_reels"],
        },
        "blockers": [],
        "honest_limits": (
            "This is not guaranteed growth optimization. "
            "This is not automatic publishing unless upload integration is actually implemented. "
            "It does not guarantee factual match reporting. "
            "It uses upstream truth safety and render quality to build publish-ready bundles. "
            "It improves delivery readiness without claiming virality or perfect SEO."
        ),
    }


def _compute_publish_readiness_score(
    render_qc: float,
    truth_safety: float,
    metadata_safety_score: float,
    output_exists: bool,
    blockers: list[str],
    warnings: list[str],
    config: PipelineConfig | None = None,
) -> float:
    """Compute final publish_readiness_score.

    Based on: render readiness, QC, caption truth safety, title/description safety,
    output existence, blocker/warning absence.
    """
    if config is None:
        config = PipelineConfig()

    if not output_exists:
        return 0.0

    # Penalties
    penalties = 0.0

    # Missing output file
    if not output_exists:
        penalties += 1.0  # Immediate fail

    # Low truth safety
    if truth_safety < config.publish_metadata_safety_threshold:
        penalties += config.publishing_penalty_cap * (1.0 - truth_safety / max(config.publish_metadata_safety_threshold, 0.001))

    # Low render QC
    if render_qc < config.publish_warning_threshold:
        penalties += config.publishing_penalty_cap * 0.5

    # Metadata overclaim
    if metadata_safety_score < config.publish_metadata_safety_threshold:
        penalties += config.publishing_penalty_cap * 0.3

    # Manual review penalty
    if blockers:
        penalties += config.publishing_penalty_cap * len(blockers) * 0.2

    # Warnings penalty
    if warnings:
        penalties += 0.02 * len(warnings)

    raw = (
        0.30 * render_qc +
        0.25 * truth_safety +
        0.20 * metadata_safety_score +
        0.15 * (1.0 - min(1.0, penalties)) +
        0.10
    )

    return _clamp(max(0.0, raw - penalties * 0.3))


def _determine_publishing_status(
    readiness_score: float,
    metadata_safety: dict[str, Any],
    output_exists: bool,
    blockers: list[str],
    exec_status: str,
    config: PipelineConfig | None = None,
) -> str:
    """Assign publishing status based on readiness score and safety checks.

    Exactly: publish_ready, publish_ready_with_warnings, needs_manual_review_before_publish, not_publishable.
    """
    if config is None:
        config = PipelineConfig()

    # Hard Rule 1: No output file → not_publishable
    if not output_exists:
        return "not_publishable"

    # Blockers → not_publishable or manual review
    if metadata_safety.get("metadata_blockers"):
        return "not_publishable"

    if blockers:
        return "needs_manual_review_before_publish"

    # Score-based status
    if readiness_score >= config.publish_ready_threshold:
        if metadata_safety.get("metadata_warnings") and config.publish_allow_ready_with_warnings:
            return "publish_ready_with_warnings"
        return "publish_ready"

    if readiness_score >= config.publish_warning_threshold:
        if config.publish_allow_ready_with_warnings:
            return "publish_ready_with_warnings"
        return "needs_manual_review_before_publish"

    if readiness_score >= config.publish_manual_review_threshold:
        return "needs_manual_review_before_publish"

    return "not_publishable"


def _build_not_publishable_bundle(
    candidate_key: str,
    output_file_path: str,
    exec_status: str,
    blockers: list[str],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build a not_publishable delivery bundle."""
    return {
        "candidate_key": candidate_key,
        "output_file_path": output_file_path,
        "output_file_exists": False,
        "publish_readiness_score": 0.0,
        "publishing_status": "not_publishable",
        "title_text": "",
        "description_text": "Clip not available — render execution failed or output missing.",
        "tag_list": [],
        "event_type_label": "unresolved_or_ambiguous_action",
        "caption_mode_label": "text_suppressed_for_visual_clarity",
        "delivery_bundle_id": f"bundle_failed_{candidate_key}",
        "platform_profiles": {},
        "render_qc_score": 0.0,
        "render_qc_score_v2": 0.0,
        "caption_truth_safety_score": 0.0,
        "metadata_safety_score": 0.0,
        "metadata_blockers": blockers or ["missing_output_file"],
        "metadata_warnings": [f"exec_status_{exec_status}"],
        "render_blockers": blockers or [],
        "render_warnings": [],
        "delivery_notes": ["Not publishable — no valid output file."],
        "created_at": "",
    }


def _build_caption_map(summary: dict[str, Any] | None) -> dict[str, dict]:
    if not summary:
        return {}
    result = {}
    for ev in summary.get("events", []):
        ck = str(ev.get("candidate_key", ""))
        if ck:
            result[ck] = ev
    return result


def _build_event_type_map(summary: dict[str, Any] | None) -> dict[str, str]:
    if not summary:
        return {}
    result = {}
    for ev in summary.get("events", []):
        ck = str(ev.get("candidate_key", ""))
        et = str(ev.get("event_type_label", "unresolved_or_ambiguous_action"))
        if ck:
            result[ck] = et
    return result


def _build_registry_map(summary: dict[str, Any] | None) -> dict[str, dict]:
    if not summary:
        return {}
    result = {}
    for entry in summary.get("output_registry_entries", []):
        ck = str(entry.get("candidate_key", ""))
        if ck:
            result[ck] = entry
    return result


def _disabled_result(
    manifest: dict,
    config: PipelineConfig,
) -> dict[str, Any]:
    return {
        "delivery_bundles": [],
        "manifest": {
            "job_id": manifest.get("job_id", "default_job"),
            "delivery_manifest_version": config.delivery_manifest_version,
            "total_delivery_bundles": 0,
            "publish_ready_count": 0, "publish_ready_with_warnings_count": 0,
            "manual_review_count": 0, "not_publishable_count": 0,
            "top_publish_candidates": [], "delivery_bundles": [],
            "manual_review_bundles": [], "not_publishable_bundles": [],
            "summary_stats": {},
        },
        "summary": {},
        "config_used": {"publishing_layer_enabled": False},
        "blockers": [{"reason": "publishing_layer_disabled"}],
        "honest_limits": "Publishing layer is disabled.",
    }


def _empty_result(config: PipelineConfig) -> dict[str, Any]:
    return {
        "delivery_bundles": [],
        "manifest": {
            "job_id": "default_job",
            "delivery_manifest_version": config.delivery_manifest_version,
            "total_delivery_bundles": 0,
            "publish_ready_count": 0, "publish_ready_with_warnings_count": 0,
            "manual_review_count": 0, "not_publishable_count": 0,
            "top_publish_candidates": [], "delivery_bundles": [],
            "manual_review_bundles": [], "not_publishable_bundles": [],
            "summary_stats": {},
        },
        "summary": {},
        "config_used": {"publishing_layer_enabled": config.publishing_layer_enabled},
        "blockers": [{"reason": "no_render_outputs"}],
        "honest_limits": (
            "No render outputs available for publishing. "
            "This is not guaranteed growth optimization. "
            "This is not automatic publishing. "
            "It uses upstream truth safety and render quality to build publish-ready bundles."
        ),
    }


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))
