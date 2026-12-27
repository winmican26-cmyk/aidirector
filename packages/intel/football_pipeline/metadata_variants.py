"""
Metadata Variants - Batch RG-10 (Component C)

Generates deterministic, truth-safe metadata variants for distribution planning.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig

_UNSAFE_TERMS = {
    "GOAL",
    "HE SCORES",
    "ASSIST",
    "RED CARD",
    "PENALTY",
    "WINNER",
    "LAST-MINUTE WINNER",
    "WORLD CLASS",
}

_TITLE_VARIANTS: dict[str, list[str]] = {
    "likely_dribble_breakthrough": ["WHAT A RUN", "TOO QUICK HERE", "HE'S FLYING", "BIG MOMENT"],
    "likely_shot_like_action": ["BIG CHANCE", "WHAT A HIT", "DANGEROUS LOOK", "SHOT AWAY"],
    "likely_scramble_box_action": ["CHAOS IN THE BOX", "STILL ALIVE", "BOX MADNESS", "DANGEROUS SCRAMBLE"],
    "likely_cutback_or_final_pass": ["NICE SETUP", "FINAL BALL", "DANGEROUS DELIVERY", "BIG OPENING"],
    "likely_cross_like_delivery": ["WHIPPED IN", "BALL SENT IN", "INTO THE AREA", "DANGER ARRIVES"],
    "likely_save_like_aftermath": ["UNREAL STOP", "HOW DID THAT STAY OUT", "BIG SAVE", "DENIED HERE"],
    "likely_clearance_or_reset_touch": ["CLEARED", "RELIEF MOMENT", "RESET PLAY"],
    "unresolved_or_ambiguous_action": ["BIG MOMENT", "INTERESTING SEQUENCE", "SOMETHING BUILDING"],
}

_DESCRIPTION_VARIANTS: dict[str, list[str]] = {
    "likely_dribble_breakthrough": [
        "A dangerous dribble-breakthrough clip with strong forward carry and safe wording.",
        "Short-form football highlight with a direct run and stable vertical framing.",
        "An attacking carry clip packaged for short-form posting without overclaiming the outcome.",
    ],
    "likely_shot_like_action": [
        "A shot-like attacking clip with strong action and conservative, truth-safe metadata.",
        "Short-form football highlight focused on a dangerous attempt and stable framing.",
        "An attacking moment packaged safely for posting without claiming a confirmed outcome.",
    ],
    "likely_scramble_box_action": [
        "A chaotic box-action clip with reactive framing and truth-safe copy.",
        "Short-form football highlight showing loose-ball danger in the area.",
        "A high-pressure scramble sequence packaged conservatively for distribution.",
    ],
    "likely_cutback_or_final_pass": [
        "A final-ball sequence with stable framing and safe descriptive packaging.",
        "Short-form football highlight centered on buildup and the final pass.",
        "A dangerous delivery clip prepared for posting without escalating the result.",
    ],
    "likely_cross_like_delivery": [
        "A cross-like delivery clip with stable framing and safe football metadata.",
        "Short-form football highlight focused on service into the area.",
        "A wide delivery moment packaged conservatively for multi-platform posting.",
    ],
    "likely_save_like_aftermath": [
        "A save-like aftermath clip with conservative wording and stable framing.",
        "Short-form football highlight focused on a denial-style moment.",
        "A goalkeeper-action clip prepared safely for distribution.",
    ],
    "likely_clearance_or_reset_touch": [
        "A defensive reset clip from match footage with conservative metadata.",
        "Short-form football highlight showing a clearance/reset action.",
    ],
    "unresolved_or_ambiguous_action": [
        "A football sequence from match footage with intentionally conservative wording.",
        "Short-form football clip with limited certainty; safe metadata kept descriptive.",
    ],
}

_TAG_VARIANTS: dict[str, list[list[str]]] = {
    "likely_dribble_breakthrough": [
        ["football", "shorts", "dribble", "highlight"],
        ["football", "soccer", "vertical", "attackingplay"],
        ["football", "highlight", "skills", "run"],
    ],
    "likely_shot_like_action": [
        ["football", "shorts", "shot", "highlight"],
        ["football", "soccer", "bigchance", "vertical"],
        ["football", "highlight", "attackingplay", "matchclip"],
    ],
    "likely_scramble_box_action": [
        ["football", "shorts", "boxaction", "highlight"],
        ["football", "soccer", "scramble", "vertical"],
        ["football", "highlight", "chaos", "matchclip"],
    ],
    "likely_cutback_or_final_pass": [
        ["football", "shorts", "finalball", "highlight"],
        ["football", "soccer", "cutback", "vertical"],
        ["football", "highlight", "delivery", "buildplay"],
    ],
    "likely_cross_like_delivery": [
        ["football", "shorts", "cross", "highlight"],
        ["football", "soccer", "delivery", "vertical"],
        ["football", "highlight", "service", "wingplay"],
    ],
    "likely_save_like_aftermath": [
        ["football", "shorts", "save", "highlight"],
        ["football", "soccer", "goalkeeper", "vertical"],
        ["football", "highlight", "denial", "matchclip"],
    ],
    "likely_clearance_or_reset_touch": [
        ["football", "shorts", "clearance", "highlight"],
        ["football", "soccer", "defensive", "vertical"],
    ],
    "unresolved_or_ambiguous_action": [
        ["football", "shorts", "highlight", "matchclip"],
        ["football", "soccer", "vertical", "moment"],
    ],
}


def generate_metadata_variants_for_bundle(
    bundle: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Generate deterministic, truth-safe metadata variants for one bundle."""
    if config is None:
        config = PipelineConfig()

    event_type = str(bundle.get("event_type_label") or "unresolved_or_ambiguous_action")
    base_title = _sanitize_text(str(bundle.get("title_text") or ""))
    metadata_safety = float(bundle.get("metadata_safety_score", 0.0) or 0.0)
    publishing_status = str(bundle.get("publishing_status") or "not_publishable")

    titles = _dedupe_preserve_order(
        [base_title] + _TITLE_VARIANTS.get(event_type, _TITLE_VARIANTS["unresolved_or_ambiguous_action"])
    )
    titles = [_sanitize_text(title) for title in titles if _is_truth_safe_text(title)]
    titles = titles[: max(1, int(config.max_distribution_title_variants))]

    descriptions = _dedupe_preserve_order(
        _DESCRIPTION_VARIANTS.get(event_type, _DESCRIPTION_VARIANTS["unresolved_or_ambiguous_action"])
    )
    descriptions = [desc.strip() for desc in descriptions if _is_truth_safe_text(desc)]
    descriptions = descriptions[: max(1, int(config.max_distribution_description_variants))]

    tag_variants = []
    for tags in _TAG_VARIANTS.get(event_type, _TAG_VARIANTS["unresolved_or_ambiguous_action"]):
        unique_tags = _dedupe_preserve_order([_sanitize_tag(tag) for tag in tags if _sanitize_tag(tag)])
        if unique_tags:
            tag_variants.append(unique_tags[: max(1, int(config.max_distribution_tag_variants))])
    tag_variants = _dedupe_tag_variants(tag_variants)[: max(1, int(config.max_distribution_tag_variants))]

    warnings: list[str] = []
    blockers: list[str] = []
    if publishing_status not in {"publish_ready", "publish_ready_with_warnings"}:
        blockers.append("bundle_not_distribution_eligible")
    if metadata_safety < config.publish_metadata_safety_threshold:
        warnings.append("metadata_safety_below_preferred_distribution_threshold")
    if len(titles) < 2:
        warnings.append("limited_title_variation")
    if len(descriptions) < 1:
        blockers.append("no_safe_description_variants")
    if len(tag_variants) < 1:
        blockers.append("no_safe_tag_variants")

    variant_quality = _clamp(
        0.45 * min(1.0, len(titles) / max(1, config.max_distribution_title_variants))
        + 0.25 * min(1.0, len(descriptions) / max(1, config.max_distribution_description_variants))
        + 0.10 * min(1.0, len(tag_variants) / max(1, config.max_distribution_tag_variants))
        + 0.20 * metadata_safety
    )

    return {
        "candidate_key": str(bundle.get("candidate_key") or ""),
        "delivery_bundle_id": str(bundle.get("delivery_bundle_id") or ""),
        "event_type_label": event_type,
        "title_variants": titles,
        "description_variants": descriptions,
        "tag_variants": tag_variants,
        "metadata_variant_quality_score": round(variant_quality, 4),
        "blockers": blockers,
        "warnings": warnings,
        "rationale": (
            f"Generated {len(titles)} title, {len(descriptions)} description, and "
            f"{len(tag_variants)} tag variants for {bundle.get('candidate_key') or 'unknown'} "
            f"using conservative, truth-safe metadata rotation."
        ),
    }


def build_metadata_variants_summary(
    delivery_manifest: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Generate metadata variants for all bundles visible to RG-10."""
    if config is None:
        config = PipelineConfig()

    if not config.metadata_variants_enabled:
        return {
            "metadata_variant_sets": [],
            "summary_stats": {},
            "blockers": [{"reason": "metadata_variants_disabled"}],
            "honest_limits": "Metadata variants are disabled.",
        }

    bundles = _collect_manifest_bundles(delivery_manifest)
    variant_sets = [generate_metadata_variants_for_bundle(bundle, config=config) for bundle in bundles]
    return {
        "metadata_variant_sets": variant_sets,
        "summary_stats": {
            "total_bundles": len(bundles),
            "bundles_with_variant_blockers": sum(1 for item in variant_sets if item.get("blockers")),
            "avg_variant_quality_score": round(
                _safe_mean([float(item.get("metadata_variant_quality_score", 0.0) or 0.0) for item in variant_sets]),
                4,
            ),
        },
        "blockers": [],
        "honest_limits": (
            "This is not guaranteed growth optimization. "
            "This is not trend prediction. "
            "It uses safe metadata variation to improve distribution workflow without claiming virality."
        ),
    }


def _collect_manifest_bundles(delivery_manifest: dict[str, Any]) -> list[dict[str, Any]]:
    bundles: list[dict[str, Any]] = []
    for key in ("delivery_bundles", "manual_review_bundles", "not_publishable_bundles"):
        bundles.extend(list(delivery_manifest.get(key, [])))
    return bundles


def _sanitize_text(text: str) -> str:
    return " ".join((text or "").strip().split())


def _sanitize_tag(tag: str) -> str:
    cleaned = "".join(ch for ch in str(tag or "").strip().lower() if ch.isalnum())
    return cleaned


def _is_truth_safe_text(text: str) -> bool:
    upper = str(text or "").upper()
    return not any(term in upper for term in _UNSAFE_TERMS)


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = item.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(item.strip())
    return result


def _dedupe_tag_variants(tag_variants: list[list[str]]) -> list[list[str]]:
    seen: set[tuple[str, ...]] = set()
    result: list[list[str]] = []
    for tags in tag_variants:
        key = tuple(tag.lower() for tag in tags)
        if key in seen:
            continue
        seen.add(key)
        result.append(tags)
    return result


def _safe_mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))
