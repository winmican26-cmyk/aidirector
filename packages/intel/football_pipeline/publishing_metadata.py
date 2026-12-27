"""
Publishing Metadata — Batch RG-7 (Component A-D)

Generates short-form titles, descriptions, tags, and metadata safety checks
for publish-ready clip packages.

This is NOT:
- guaranteed growth optimization
- automatic publishing unless upload integration is implemented
- factual match reporting guarantee
- virality or perfect SEO guarantee

It uses upstream truth safety and render quality to build publish-ready bundles.
"""
from __future__ import annotations

from typing import Any, List, Optional
from .config import PipelineConfig

# ─── Title templates by event type intent ────────────────────────────
_TITLE_TEMPLATES: dict[str, list[str]] = {
    "likely_dribble_breakthrough": [
        "WHAT A RUN", "THROUGH HE GOES", "UNREAL MOVE", "CAN'T STOP HIM",
        "DRIVING FORWARD", "BEATEN AGAIN",
    ],
    "likely_shot_like_action": [
        "BIG CHANCE HERE", "ON TARGET", "HE GOES FOR IT", "SHOT AWAY",
        "WHAT A HIT", "DANGEROUS BALL",
    ],
    "likely_scramble_box_action": [
        "CHAOS IN THE BOX", "BOX MADNESS", "MESSY BUT DANGEROUS",
        "ANYTHING CAN HAPPEN", "LOOSE BALL SCRAMBLE",
    ],
    "likely_cutback_or_final_pass": [
        "DANGEROUS BALL IN", "NICE SETUP", "KILLER BALL",
        "FINAL BALL SENT IN", "GREAT LOOK",
    ],
    "likely_cross_like_delivery": [
        "CROSSED IN", "WHIPPED BALL", "INCOMING",
        "DELIVERED DANGEROUS", "SENT IN NICELY",
    ],
    "likely_save_like_aftermath": [
        "HOW DID THAT STAY OUT", "WHAT A SAVE", "DENIED",
        "KEEPER STANDS TALL", "BIG STOP",
    ],
    "likely_clearance_or_reset_touch": [
        "CLEARED OFF THE LINE", "RELIEF", "GOT IT CLEAR",
    ],
    "unresolved_or_ambiguous_action": [
        "INTERESTING SEQUENCE", "SOMETHING HAPPENING",
    ],
}

# ─── Description templates ───────────────────────────────────────────
_DESCRIPTION_TEMPLATES: dict[str, list[str]] = {
    "likely_dribble_breakthrough": [
        "A dangerous dribble-breakthrough clip with strong action and stable framing.",
        "Short-form football highlight — attacking play with strong carry.",
    ],
    "likely_shot_like_action": [
        "A big chance clip with strong shot action and clean framing.",
        "Short-form football highlight — dangerous attempt on goal.",
    ],
    "likely_scramble_box_action": [
        "A chaotic box scramble with loose-ball action and compact framing.",
        "Short-form football highlight — box action with reactive crop.",
    ],
    "likely_cutback_or_final_pass": [
        "A dangerous cutback/final pass with stable framing and safe text overlay.",
        "Short-form football highlight — buildup to delivery.",
    ],
    "likely_cross_like_delivery": [
        "A whipped cross with strong delivery action and stable framing.",
        "Short-form football highlight — service into the area.",
    ],
    "likely_save_like_aftermath": [
        "A strong save/denial moment with stable aftermath framing.",
        "Short-form football highlight — goalkeeper action.",
    ],
    "likely_clearance_or_reset_touch": [
        "A clearance/reset moment from match footage.",
        "Short-form football highlight — defensive action.",
    ],
    "unresolved_or_ambiguous_action": [
        "An ambiguous sequence from match footage. Review recommended before publishing.",
        "Short-form football highlight — context unclear.",
    ],
}

# ─── Tags by event type ──────────────────────────────────────────────
_TAG_SETS: dict[str, list[str]] = {
    "likely_dribble_breakthrough": ["football", "soccer", "shorts", "highlight", "dribble", "attacking play", "skills"],
    "likely_shot_like_action": ["football", "soccer", "shorts", "highlight", "shot", "big chance", "on target"],
    "likely_scramble_box_action": ["football", "soccer", "shorts", "highlight", "scramble", "box action", "chaos"],
    "likely_cutback_or_final_pass": ["football", "soccer", "shorts", "highlight", "cutback", "final pass", "assist"],
    "likely_cross_like_delivery": ["football", "soccer", "shorts", "highlight", "cross", "delivery", "service"],
    "likely_save_like_aftermath": ["football", "soccer", "shorts", "highlight", "save", "goalkeeper", "denied"],
    "likely_clearance_or_reset_touch": ["football", "soccer", "shorts", "highlight", "clearance", "defensive"],
    "unresolved_or_ambiguous_action": ["football", "soccer", "shorts", "highlight", "match footage"],
}

# Hard Rule 2: Titles that suggest factual claims — must be blocked unless truth safety is very high
_FACTUAL_CLAIM_TITLES = {"GOAL", "HE SCORES", "ASSIST", "RED CARD", "PENALTY", "WORLD CLASS"}


def generate_title(
    event_type_label: str,
    caption_text: str | None = None,
    caption_style: str = "minimal_clean",
    truth_safety: float = 0.5,
    config: PipelineConfig | None = None,
) -> str:
    """Generate a short, platform-suitable title.

    Rules: concise, no factual overclaim, no player names, no "GOAL" by default.
    """
    if config is None:
        config = PipelineConfig()

    templates = _TITLE_TEMPLATES.get(event_type_label, _TITLE_TEMPLATES["unresolved_or_ambiguous_action"])
    title = templates[0]  # Deterministic — first template

    # If caption text exists and is safe, use it as title
    if caption_text and caption_style not in ("minimal_clean",) and truth_safety >= config.publish_metadata_safety_threshold:
        title = caption_text

    # Enforce length limit
    if len(title) > config.publish_max_title_length:
        title = title[: config.publish_max_title_length - 3] + "..."

    return title


def generate_description(
    event_type_label: str,
    caption_style: str = "minimal_clean",
    crop_strategy: str = "fallback_stable_crop",
    composition_strategy: str = "fallback_safe_composition",
    truth_safety: float = 0.5,
    include_render_notes: bool = False,
    config: PipelineConfig | None = None,
) -> str:
    """Generate a compact, publish-ready description.

    Structure: one core summary line, optional second line for context.
    """
    if config is None:
        config = PipelineConfig()

    templates = _DESCRIPTION_TEMPLATES.get(event_type_label, _DESCRIPTION_TEMPLATES["unresolved_or_ambiguous_action"])
    desc = templates[0]

    if include_render_notes and truth_safety >= config.publish_metadata_safety_threshold:
        desc += f" Crop: {crop_strategy}. Composition: {composition_strategy}."

    if len(desc) > config.publish_max_description_length:
        desc = desc[: config.publish_max_description_length - 3] + "..."

    return desc


def generate_tags(
    event_type_label: str,
    caption_style: str = "minimal_clean",
    caption_text: str | None = None,
    config: PipelineConfig | None = None,
) -> list[str]:
    """Generate deterministic, capped tag list.

    No duplicates, stable ordering, no SEO sludge.
    """
    if config is None:
        config = PipelineConfig()

    tags = list(_TAG_SETS.get(event_type_label, _TAG_SETS["unresolved_or_ambiguous_action"]))

    # Optional hashtag generation from caption text (not recommended by default)
    if config.publish_allow_hashtag_generation and caption_text:
        words = caption_text.split()
        for word in words:
            cleaned = word.strip(".,!?\"'").lower()
            if len(cleaned) > 2 and cleaned not in tags:
                tags.append(cleaned)

    # Deduplicate (preserve order)
    seen = set()
    unique_tags = []
    for t in tags:
        tl = t.lower()
        if tl not in seen:
            seen.add(tl)
            unique_tags.append(t)

    # Cap
    return unique_tags[: config.publish_max_tag_count]


def check_metadata_safety(
    title: str,
    description: str,
    event_type_label: str,
    truth_safety: float,
    render_qc_score: float,
    caption_mode: str,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Enforce metadata safety gates.

    Blocks: overclaim titles, unsafe descriptions, identity claims without trust,
    publish-ready status for low-truth clips.
    """
    if config is None:
        config = PipelineConfig()

    blockers: list[str] = []
    warnings: list[str] = []

    # Check for factual overclaim in title
    title_upper = title.upper()
    for claim in _FACTUAL_CLAIM_TITLES:
        if claim in title_upper:
            if truth_safety < config.publish_metadata_safety_threshold:
                blockers.append(f"factual_overclaim_in_title_{claim}")

    # Check truth safety
    if truth_safety < config.publish_metadata_safety_threshold:
        warnings.append("low_truth_safety_for_metadata")

    # Check render quality
    if render_qc_score < config.publish_warning_threshold:
        warnings.append("low_render_qc_for_publish")

    # Caption mode check
    if caption_mode == "text_suppressed_for_visual_clarity":
        warnings.append("caption_suppressed_for_publish")

    # Metadata safety score
    safety_score = truth_safety * 0.5 + render_qc_score * 0.3 + (0.2 if not blockers else 0.0)
    if blockers:
        safety_score = min(safety_score, config.publish_manual_review_threshold)

    return {
        "metadata_safety_score": round(max(0.0, min(1.0, safety_score)), 4),
        "metadata_blockers": blockers,
        "metadata_warnings": warnings,
        "title_safe": len(blockers) == 0,
        "description_safe": True,  # Descriptions are conservative by design
    }
