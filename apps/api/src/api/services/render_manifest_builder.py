"""Build RenderManifest objects from a DirectorPlan.

The single conversion point: editorial intent (DirectorPlan) → executable
intent (RenderManifest). Every cross-cutting concern that needs to land
on the FFmpeg side gets translated here:

  - aspect_ratio + platform_optimizer preset → output_width × output_height
  - render_style + renderer_registry → renderer dispatch slot
  - caption_style → caption_mode (downcast for safety)
  - filename template → fully-rendered output filename
  - safety thresholds → min/max duration enforcement via the registry

Outputs are individually validated against the renderer registry; invalid
manifests are excluded (with reasons in `unrenderable`) rather than thrown,
so a partial plan can still ship the renderable variants.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from pathlib import Path

from api.schemas.director_plan import (
    CaptionStyle,
    DirectorPlan,
    PlatformTarget,
    SelectedCandidate,
    Variant,
)
from api.schemas.render_manifest import (
    BitratePreset,
    CaptionMode,
    RenderManifest,
)
from api.services.intel.renderer_registry import (
    CompatibilityResult,
    get_renderer,
    renderer_for_style,
    validate_manifest,
)
from api.services.platform_optimizer import filename_for, get_preset

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ManifestBuildResult:
    manifests: tuple[RenderManifest, ...]
    unrenderable: tuple[tuple[str, str, CompatibilityResult], ...]
    """Triples of (candidate_id, variant_id, reason) for excluded combos."""


def build_manifests(
    *,
    plan: DirectorPlan,
    source_uri: str,
    tenant_id: str,
    tenant_slug: str,
    source_path: Path | None = None,
    source_duration_s: float | None = None,
    srt_output_dir: Path | None = None,
    skip_caption_candidate_ids: set[str] | None = None,
) -> ManifestBuildResult:
    """Convert all variants in a DirectorPlan into RenderManifest objects.

    Variants that fail renderer-compatibility validation are excluded with
    a recorded reason. The caller decides whether to surface, retry, or
    fail the whole batch.

    Optional enrichment: when `source_path` and `srt_output_dir` are both
    provided, each candidate is transcribed once and its title/SRT are reused
    across variants. Callers that omit these params get no caption overlay.
    `source_duration_s` is required for viral title position logic when
    source_path is supplied; pass Upload.duration_s.
    """
    manifests: list[RenderManifest] = []
    unrenderable: list[tuple[str, str, CompatibilityResult]] = []
    overlay_cache: dict[str, tuple[str | None, str | None, dict[str, str]]] = {}

    for candidate in plan.selected_candidates:
        for variant in candidate.variants:
            manifest = _build_one(
                plan=plan,
                candidate=candidate,
                variant=variant,
                source_uri=source_uri,
                tenant_id=tenant_id,
                tenant_slug=tenant_slug,
                source_path=source_path,
                source_duration_s=source_duration_s,
                srt_output_dir=srt_output_dir,
                overlay_cache=overlay_cache,
                skip_caption_candidate_ids=skip_caption_candidate_ids or set(),
            )
            result = validate_manifest(manifest)
            if not result.compatible:
                unrenderable.append((candidate.candidate_id, variant.variant_id, result))
                continue
            manifests.append(manifest)

    return ManifestBuildResult(manifests=tuple(manifests), unrenderable=tuple(unrenderable))


# --- Internals --------------------------------------------------------------


def _build_one(
    *,
    plan: DirectorPlan,
    candidate: SelectedCandidate,
    variant: Variant,
    source_uri: str,
    tenant_id: str,
    tenant_slug: str,
    source_path: Path | None = None,
    source_duration_s: float | None = None,
    srt_output_dir: Path | None = None,
    overlay_cache: dict[str, tuple[str | None, str | None, dict[str, str]]] | None = None,
    skip_caption_candidate_ids: set[str] | None = None,
) -> RenderManifest:
    preset = get_preset(variant.platform)
    width, height = preset["resolution"]

    # Cap clip duration to the platform duration cap; the editorial clip
    # duration may exceed the platform cap for some variants.
    duration = min(float(candidate.duration), float(variant.duration_cap))
    clip_start = float(candidate.clip_start)
    clip_end = clip_start + duration

    renderer = renderer_for_style(candidate.render_style)
    cap = get_renderer(renderer)
    bitrate_preset = _bitrate_preset_for_platform(variant.platform)
    bitrate_kbps = int(preset["bitrate_kbps"])
    crf = int(preset["crf"])
    caption_mode = _caption_mode_for_style(candidate.caption_style, renderer)
    crop_mode = _crop_mode_for_renderer(
        candidate.crop_strategy,
        renderer,
        aspect_ratio=variant.aspect_ratio,
    )
    watermark = variant.watermark and "watermark" in cap.capabilities
    watermark_text: str | None = None
    watermark_position: str = "bottom-right"
    watermark_forensic: bool = False
    if variant.watermark_config:
        watermark_text = variant.watermark_config.text
        watermark_position = variant.watermark_config.position
        watermark_forensic = variant.watermark_config.forensic
    normalize_audio = "normalize_audio" in cap.capabilities
    filename = filename_for(variant.platform, tenant_slug, candidate.candidate_id)

    title: str | None = None
    subtitle_uri: str | None = None
    caption_status = {"status": "not_attempted", "engine": "none"}
    if candidate.candidate_id in (skip_caption_candidate_ids or set()):
        caption_status = {"status": "persisted", "engine": "cached"}
    elif source_path is not None and srt_output_dir is not None:
        if overlay_cache is not None and candidate.candidate_id in overlay_cache:
            title, subtitle_uri, caption_status = overlay_cache[candidate.candidate_id]
        else:
            title, subtitle_uri, caption_status = _enrich_overlays(
                source_path=source_path,
                clip_start=clip_start,
                clip_end=clip_end,
                source_duration_s=source_duration_s or duration,
                candidate_id=candidate.candidate_id,
                variant_id=variant.variant_id,
                srt_output_dir=srt_output_dir,
            )
            if overlay_cache is not None:
                overlay_cache[candidate.candidate_id] = (
                    title,
                    subtitle_uri,
                    caption_status,
                )

    return RenderManifest(
        render_job_id=str(uuid.uuid4()),
        candidate_id=candidate.candidate_id,
        upload_id=plan.upload_id,
        job_id=plan.job_id,
        tenant_id=tenant_id,
        source_uri=source_uri,
        clip_start=clip_start,
        clip_end=clip_end,
        duration=duration,
        platform=variant.platform,
        aspect_ratio=variant.aspect_ratio,
        output_width=int(width),
        output_height=int(height),
        fps=30,
        output_container="mp4",
        bitrate_preset=bitrate_preset,
        bitrate_kbps=bitrate_kbps,
        crf=crf,
        renderer=renderer,
        render_style=candidate.render_style,
        caption_mode=caption_mode,
        crop_mode=crop_mode,
        watermark=watermark,
        watermark_text=watermark_text,
        watermark_position=watermark_position,
        watermark_forensic=watermark_forensic,
        normalize_audio=normalize_audio,
        title=title,
        subtitle_uri=subtitle_uri,
        filename_template=preset["filename_template"],
        output_filename=filename,
        execution_metadata={
            "content_type": plan.content_type,
            "pacing": candidate.pacing,
            "hook_options": list(candidate.hook_options),
            "caption_safe_zone": variant.caption_safe_zone,
            "caption_status": caption_status["status"],
            "caption_engine": caption_status["engine"],
            "platform": variant.platform,
            "platform_preset": dict(preset),
        },
    )


def _enrich_overlays(
    *,
    source_path: Path,
    clip_start: float,
    clip_end: float,
    source_duration_s: float,
    candidate_id: str,
    variant_id: str,
    srt_output_dir: Path,
) -> tuple[str | None, str | None, dict[str, str]]:
    """Transcribe a clip slice and derive a viral title plus caption status.

    Both are best-effort: any failure returns (None, None) so the caller still
    gets a valid manifest — without overlays rather than crashing.
    """
    from api.services.transcribe import transcribe_to_srt
    from api.services.viral_title import TitleHints, build_title, read_srt_text

    srt_path = srt_output_dir / f"{candidate_id}_{variant_id}.srt"
    try:
        result = transcribe_to_srt(source_path, clip_start, clip_end, srt_path)
    except Exception as exc:
        log.warning("render_manifest: captions unavailable (%s)", type(exc).__name__)
        return None, None, {"status": "failed", "engine": "none"}

    caption_status = {
        "status": "generated" if result.engine != "fallback" else "unavailable",
        "engine": result.engine,
    }
    if result.engine == "fallback" or result.segments <= 0:
        return None, None, caption_status

    transcript = read_srt_text(srt_path)
    title = build_title(
        TitleHints(
            transcript=transcript,
            index=1,
            total=1,
            clip_start_s=clip_start,
            source_duration_s=source_duration_s,
        )
    )
    return title, str(srt_path.resolve()), caption_status


def _bitrate_preset_for_platform(platform: PlatformTarget) -> BitratePreset:
    # Cheap mapping for now; real ML/heuristic tuning lands later.
    if platform in ("youtube_shorts",):
        return "high"
    if platform in ("tiktok", "instagram_reels"):
        return "medium"
    return "medium"


def _caption_mode_for_style(style: CaptionStyle, renderer: str) -> CaptionMode:
    """Downcast editorial caption_style to a renderer-supported caption_mode.

    If the renderer supports the editorial mode, use it. Otherwise fall back
    in this order: basic → off. The registry is the source of truth; this
    function never invents an unsupported mode.
    """
    cap = get_renderer(renderer)  # type: ignore[arg-type]
    desired: CaptionMode
    if style == "sports_hype":
        desired = "sports_hype"
    elif style == "documentary":
        desired = "documentary"
    else:
        desired = "basic"
    if desired in cap.supported_caption_modes:
        return desired
    for fallback in ("basic", "off"):
        if fallback in cap.supported_caption_modes:
            return fallback  # type: ignore[return-value]
    return "off"


def _crop_mode_for_renderer(crop_mode, renderer, *, aspect_ratio: str = "16:9"):  # noqa: ANN001
    """Resolve crop mode, enforcing smart fill for every vertical variant."""
    cap = get_renderer(renderer)
    if aspect_ratio == "9:16" and "smart" in cap.supported_crop_modes:
        return "smart"
    if crop_mode in cap.supported_crop_modes:
        return crop_mode
    if "center" in cap.supported_crop_modes:
        return "center"
    return next(iter(cap.supported_crop_modes))
