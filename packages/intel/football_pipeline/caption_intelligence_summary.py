from __future__ import annotations

from collections import Counter
from typing import Any

from .config import PipelineConfig


def build_caption_intelligence_summary(
    caption_generation_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None:
        config = PipelineConfig()

    events = list(caption_generation_summary.get("events", []))
    family_counts = Counter(str(event.get("caption_template_family", "unknown")) for event in events)
    primary_phrases = Counter(
        str(event.get("primary_caption_text", "") or "")
        for event in events
        if str(event.get("primary_caption_text", "") or "").strip()
    )
    repeated_phrases = {phrase: count for phrase, count in primary_phrases.items() if count > 1}
    fallback_count = sum(1 for event in events if event.get("caption_text_fallback_applied"))
    downgrade_count = sum(1 for event in events if event.get("caption_truth_downgrade_applied"))
    guarantee_pass_count = sum(1 for event in events if event.get("caption_nonempty_text_guarantee_passed"))
    repetition_warnings = sum(1 for event in events if event.get("caption_repetition_warning"))
    intelligence_scores = [float(event.get("caption_intelligence_quality_score", 0.0) or 0.0) for event in events]
    repetition_risks = [float(event.get("caption_repetition_risk", 0.0) or 0.0) for event in events]

    payload = {
        "events": events,
        "summary": {
            "total_events": len(events),
            "caption_family_usage_counts": dict(family_counts),
            "repeated_phrase_counts": repeated_phrases,
            "fallback_count": fallback_count,
            "truth_downgrade_count": downgrade_count,
            "nonempty_guarantee_pass_count": guarantee_pass_count,
            "nonempty_guarantee_fail_count": len(events) - guarantee_pass_count,
            "caption_repetition_warning_count": repetition_warnings,
            "avg_caption_intelligence_quality_score": round(_safe_mean(intelligence_scores), 4),
            "avg_caption_repetition_risk": round(_safe_mean(repetition_risks), 4),
        },
        "config_used": {
            "caption_intelligence_upgrade_enabled": config.caption_intelligence_upgrade_enabled,
            "caption_variation_enabled": config.caption_variation_enabled,
            "caption_two_stage_variation_enabled": config.caption_two_stage_variation_enabled,
            "max_caption_family_repetition_ratio": config.max_caption_family_repetition_ratio,
            "caption_repetition_warning_threshold": config.caption_repetition_warning_threshold,
            "caption_intelligence_quality_threshold": config.caption_intelligence_quality_threshold,
            "caption_fallback_seed_strategy": config.caption_fallback_seed_strategy,
            "allow_safe_two_stage_reactions": config.allow_safe_two_stage_reactions,
        },
        "blockers": list(caption_generation_summary.get("blockers", [])),
        "honest_limits": (
            "This is not semantic commentary generation. "
            "This is not player-aware narration. "
            "It uses deterministic safe phrase families and controlled variation. "
            "It improves perceived intelligence and reduces repetition without claiming deeper football understanding."
        ),
    }
    for key in ("truth_source", "truth_confidence_class", "truth_fallback_reason", "strict_real_mode_blocked"):
        if key in caption_generation_summary:
            payload[key] = caption_generation_summary[key]
    return payload


def _safe_mean(values: list[float]) -> float:
    cleaned = [float(value) for value in values if value is not None]
    if not cleaned:
        return 0.0
    return sum(cleaned) / len(cleaned)
