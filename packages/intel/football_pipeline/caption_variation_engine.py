from __future__ import annotations

import copy
import hashlib
import re
from typing import Any

from .config import PipelineConfig

_GENERIC_FALLBACK_PHRASE = "BIG MOMENT"
_UNSAFE_FACTUAL_PATTERNS = (
    re.compile(r"\bgoal\b", re.IGNORECASE),
    re.compile(r"\bscores?\b", re.IGNORECASE),
    re.compile(r"\bscored\b", re.IGNORECASE),
    re.compile(r"\bassist\b", re.IGNORECASE),
    re.compile(r"\bwinner\b", re.IGNORECASE),
    re.compile(r"\bequali[sz]er\b", re.IGNORECASE),
)

_CAPTION_FAMILY_LIBRARY: dict[str, dict[str, Any]] = {
    "likely_shot_like_action": {
        "family": "shot_like_urgent",
        "primary": ["BIG CHANCE", "SO CLOSE", "WHAT A HIT", "ALMOST THERE", "DANGER NOW"],
        "secondary": ["SO CLOSE", "BIG MOMENT", "NEAR PAYOFF", "WHAT A STRIKE"],
    },
    "likely_dribble_breakthrough": {
        "family": "dribble_breakthrough_burst",
        "primary": ["WHAT A RUN", "TOO QUICK", "HE'S FLYING", "STRAIGHT THROUGH", "BURSTING PAST"],
        "secondary": ["TOO QUICK", "CAN'T STOP HIM", "PACE AGAIN", "GLIDING THROUGH"],
    },
    "likely_cross_like_delivery": {
        "family": "cross_delivery_danger",
        "primary": ["DANGEROUS DELIVERY", "BALL INTO THE BOX", "WHIPPED IN", "HERE IT COMES", "DROPPED IN"],
        "secondary": ["INTO TROUBLE", "DANGER ARRIVES", "RIGHT INTO THE AREA", "THE BALL IS LIVE"],
    },
    "likely_cutback_or_final_pass": {
        "family": "cutback_opening_final_ball",
        "primary": ["BIG OPENING", "WHAT A PASS", "RIGHT ACROSS", "DANGEROUS BALL", "FINAL BALL"],
        "secondary": ["WIDE OPEN", "ONE MORE PASS", "SET UP NICELY", "PLAYED ACROSS"],
    },
    "likely_scramble_box_action": {
        "family": "scramble_box_chaos",
        "primary": ["CHAOS IN THE BOX", "SCRAMBLE", "STILL ALIVE", "ANYTHING CAN HAPPEN", "SECOND BALL"],
        "secondary": ["STILL THERE", "SO MESSY", "NOT CLEARED", "BOX CHAOS"],
    },
    "likely_save_like_aftermath": {
        "family": "save_aftermath_denial",
        "primary": ["HOW DID THAT STAY OUT", "UNREAL STOP", "STILL OUT", "WHAT A MOMENT", "DENIED AGAIN"],
        "secondary": ["STILL DENIED", "SO CLOSE", "NO WAY THROUGH", "WHAT A STOP"],
    },
    "likely_clearance_or_reset_touch": {
        "family": "clearance_reset_minimal",
        "primary": ["CLEARED", "OUT FOR NOW", "RESET", "AWAY FOR NOW"],
        "secondary": [],
    },
    "unresolved_or_ambiguous_action": {
        "family": "ambiguous_generic_tension",
        "primary": ["BIG MOMENT", "PRESSURE BUILDING", "DANGEROUS PHASE", "TENSION RISING"],
        "secondary": ["STILL DEVELOPING", "BUILDING UP", "WATCH THIS"],
    },
}


def build_caption_intelligence_output(
    event: dict[str, Any],
    *,
    caption_generation_summary: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    event_copy = copy.deepcopy(event)
    usage_state = copy.deepcopy(caption_generation_summary.get("_caption_intelligence_usage_state", {}))
    total_events = max(int(caption_generation_summary.get("_caption_total_events", 0) or 0), 1)
    family_counts = dict(usage_state.get("family_counts", {}))
    phrase_counts = dict(usage_state.get("phrase_counts", {}))
    event_index = int(usage_state.get("event_index", 0) or 0)

    event_type = str(event_copy.get("event_type_label", "unresolved_or_ambiguous_action"))
    family_info = _CAPTION_FAMILY_LIBRARY.get(
        event_type,
        _CAPTION_FAMILY_LIBRARY["unresolved_or_ambiguous_action"],
    )
    family_name = str(family_info["family"])
    variation_index = _deterministic_variation_index(event_copy, config=config)
    truth_safety = float(event_copy.get("caption_truth_safety_score", 0.0) or 0.0)
    caption_mode = str(event_copy.get("caption_mode_label", "text_suppressed_for_visual_clarity"))
    layout_conf = float(event_copy.get("caption_layout_plan", {}).get("layout_confidence", 0.0) or 0.0)
    timing_fit = float(event_copy.get("caption_timing_plan", {}).get("timing_fit_score", 0.0) or 0.0)

    original_primary = str(event_copy.get("primary_caption_text", "") or "")
    original_secondary = str(event_copy.get("secondary_caption_text", "") or "")
    original_commentary = str(event_copy.get("commentary_text", "") or "")

    truth_downgrade_applied = False
    caption_text_fallback_applied = bool(event_copy.get("caption_text_fallback_applied", False))

    upgraded_primary, primary_variation_index = _select_family_phrase(
        family_info.get("primary", []),
        family_name=family_name,
        variation_index=variation_index,
        phrase_counts=phrase_counts,
        total_events=total_events,
        config=config,
    )
    upgraded_secondary, _ = _select_family_phrase(
        family_info.get("secondary", []),
        family_name=family_name,
        variation_index=variation_index + 1,
        phrase_counts=phrase_counts,
        total_events=total_events,
        config=config,
    )

    primary_text = original_primary
    secondary_text = original_secondary
    commentary_text = original_commentary

    if caption_mode != "text_suppressed_for_visual_clarity":
        if _requires_truth_downgrade(original_primary, truth_safety, config):
            primary_text = upgraded_primary
            truth_downgrade_applied = True
        elif config.caption_variation_enabled:
            primary_text = upgraded_primary

        if _requires_truth_downgrade(original_secondary, truth_safety, config):
            secondary_text = upgraded_secondary
            truth_downgrade_applied = True
        elif config.caption_two_stage_variation_enabled and upgraded_secondary:
            secondary_text = upgraded_secondary

        if commentary_text and _requires_truth_downgrade(commentary_text, truth_safety, config):
            commentary_text = None
            truth_downgrade_applied = True

        if _should_force_two_stage(event_type, caption_mode, config) and upgraded_secondary:
            caption_mode = "two_stage_caption"
            if not secondary_text:
                secondary_text = upgraded_secondary

        if not any([primary_text.strip(), secondary_text.strip(), commentary_text.strip()]):
            primary_text = upgraded_primary or _GENERIC_FALLBACK_PHRASE
            caption_text_fallback_applied = True

    nonempty_guarantee_passed = (
        caption_mode == "text_suppressed_for_visual_clarity"
        or any([primary_text.strip(), secondary_text.strip(), commentary_text.strip()])
    )

    projected_family_count = family_counts.get(family_name, 0) + 1
    projected_phrase_count = phrase_counts.get(primary_text, 0) + 1 if primary_text else 0
    family_ratio = projected_family_count / max(event_index + 1, 1)
    phrase_ratio = projected_phrase_count / max(event_index + 1, 1)
    repetition_risk = _clamp(max(family_ratio, phrase_ratio, phrase_counts.get(_GENERIC_FALLBACK_PHRASE, 0) / total_events if total_events else 0.0))
    repetition_warning = (
        repetition_risk >= config.caption_repetition_warning_threshold
        or family_ratio > config.max_caption_family_repetition_ratio
    )

    quality_score = _compute_caption_intelligence_quality_score(
        truth_safety=truth_safety,
        event_type=event_type,
        family_name=family_name,
        variation_quality=1.0 if primary_text != _GENERIC_FALLBACK_PHRASE else 0.65,
        repetition_risk=repetition_risk,
        layout_confidence=layout_conf,
        timing_fit=timing_fit,
        config=config,
    )

    if caption_mode == "text_suppressed_for_visual_clarity":
        intelligence_mode = "suppressed_minimal"
    elif truth_downgrade_applied:
        intelligence_mode = "truth_downgraded_family_safe"
    elif caption_text_fallback_applied:
        intelligence_mode = "family_fallback_safe"
    elif caption_mode == "two_stage_caption":
        intelligence_mode = "two_stage_family_safe"
    else:
        intelligence_mode = "family_varied_safe"

    event_copy.update({
        "caption_mode_label": caption_mode,
        "primary_caption_text": primary_text,
        "secondary_caption_text": secondary_text,
        "commentary_text": commentary_text or None,
        "caption_intelligence_mode": intelligence_mode,
        "caption_intelligence_quality_score": round(quality_score, 4),
        "caption_template_family": family_name,
        "caption_variation_index": primary_variation_index,
        "caption_text_fallback_applied": bool(caption_text_fallback_applied),
        "caption_truth_downgrade_applied": bool(truth_downgrade_applied),
        "caption_nonempty_text_guarantee_passed": bool(nonempty_guarantee_passed),
        "caption_repetition_risk": round(repetition_risk, 4),
        "caption_template_family_usage_count": projected_family_count,
        "caption_repetition_warning": bool(repetition_warning),
        "caption_intelligence_rationale": _build_caption_intelligence_rationale(
            truth_downgrade_applied=truth_downgrade_applied,
            fallback_applied=caption_text_fallback_applied,
            event_type=event_type,
            family_name=family_name,
            repetition_risk=repetition_risk,
        ),
    })
    return event_copy


def upgrade_caption_generation_result(
    result: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None:
        config = PipelineConfig()

    if not config.caption_intelligence_upgrade_enabled:
        return copy.deepcopy(result)

    upgraded = copy.deepcopy(result)
    events = list(upgraded.get("events", []))
    usage_state = {
        "family_counts": {},
        "phrase_counts": {},
        "event_index": 0,
    }
    upgraded_events: list[dict[str, Any]] = []
    total_events = len(events)

    for event in events:
        event_context = {
            "_caption_intelligence_usage_state": usage_state,
            "_caption_total_events": total_events,
        }
        upgraded_event = build_caption_intelligence_output(
            event,
            caption_generation_summary=event_context,
            config=config,
        )
        upgraded_events.append(upgraded_event)
        family_name = str(upgraded_event.get("caption_template_family", "unknown"))
        primary_text = str(upgraded_event.get("primary_caption_text", "") or "")
        usage_state["family_counts"][family_name] = usage_state["family_counts"].get(family_name, 0) + 1
        if primary_text:
            usage_state["phrase_counts"][primary_text] = usage_state["phrase_counts"].get(primary_text, 0) + 1
        usage_state["event_index"] = usage_state.get("event_index", 0) + 1

    upgraded["events"] = upgraded_events
    summary = dict(upgraded.get("summary", {}))
    intelligence_scores = [float(event.get("caption_intelligence_quality_score", 0.0) or 0.0) for event in upgraded_events]
    repetition_risks = [float(event.get("caption_repetition_risk", 0.0) or 0.0) for event in upgraded_events]
    summary.update({
        "caption_intelligence_upgrade_enabled": config.caption_intelligence_upgrade_enabled,
        "caption_family_usage_counts": dict(usage_state["family_counts"]),
        "repeated_phrase_counts": {k: v for k, v in usage_state["phrase_counts"].items() if v > 1},
        "caption_intelligence_fallback_count": sum(1 for event in upgraded_events if event.get("caption_text_fallback_applied")),
        "caption_truth_downgrade_count": sum(1 for event in upgraded_events if event.get("caption_truth_downgrade_applied")),
        "caption_nonempty_guarantee_pass_count": sum(1 for event in upgraded_events if event.get("caption_nonempty_text_guarantee_passed")),
        "caption_nonempty_guarantee_fail_count": sum(1 for event in upgraded_events if not event.get("caption_nonempty_text_guarantee_passed")),
        "avg_caption_intelligence_quality_score": round(_safe_mean(intelligence_scores), 4),
        "avg_caption_repetition_risk": round(_safe_mean(repetition_risks), 4),
    })
    upgraded["summary"] = summary
    return upgraded


def _deterministic_variation_index(event: dict[str, Any], *, config: PipelineConfig) -> int:
    strategy = config.caption_fallback_seed_strategy
    candidate_key = str(event.get("candidate_key", "") or "candidate")
    event_type = str(event.get("event_type_label", "") or "unknown")
    event_id = str(event.get("event_id", "") or "event")
    event_time = (
        event.get("clip_start_sec")
        if event.get("clip_start_sec") is not None
        else event.get("start_sec", 0.0)
    )
    time_key = f"{float(event_time or 0.0):.3f}"
    if strategy == "candidate_key_only":
        seed = f"{candidate_key}|{event_type}"
    elif strategy == "event_type_time":
        seed = f"{event_type}|{time_key}|{event_id}"
    else:
        seed = f"{candidate_key}|{event_type}|{time_key}|{event_id}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def _select_family_phrase(
    phrases: list[str],
    *,
    family_name: str,
    variation_index: int,
    phrase_counts: dict[str, int],
    total_events: int,
    config: PipelineConfig,
) -> tuple[str, int]:
    if not phrases:
        return "", 0

    ordered_indices = [(variation_index + idx) % len(phrases) for idx in range(len(phrases))]
    best_index = ordered_indices[0]
    best_score = float("inf")
    for idx in ordered_indices:
        phrase = phrases[idx]
        projected_count = phrase_counts.get(phrase, 0) + 1
        projected_ratio = projected_count / max(total_events, 1)
        penalty = projected_count + (1.0 if projected_ratio > config.max_caption_family_repetition_ratio else 0.0)
        if penalty < best_score:
            best_score = penalty
            best_index = idx
    return phrases[best_index], best_index


def _requires_truth_downgrade(text: str, truth_safety_score: float, config: PipelineConfig) -> bool:
    if not text.strip():
        return False
    if truth_safety_score < config.caption_truth_safety_threshold:
        return True
    return any(pattern.search(text) for pattern in _UNSAFE_FACTUAL_PATTERNS)


def _should_force_two_stage(event_type: str, caption_mode: str, config: PipelineConfig) -> bool:
    if not config.caption_allow_two_stage_caption:
        return False
    if not config.caption_two_stage_variation_enabled:
        return False
    if not config.allow_safe_two_stage_reactions:
        return False
    if caption_mode == "text_suppressed_for_visual_clarity":
        return False
    return event_type in {
        "likely_shot_like_action",
        "likely_dribble_breakthrough",
        "likely_cross_like_delivery",
        "likely_cutback_or_final_pass",
        "likely_scramble_box_action",
        "likely_save_like_aftermath",
    }


def _compute_caption_intelligence_quality_score(
    *,
    truth_safety: float,
    event_type: str,
    family_name: str,
    variation_quality: float,
    repetition_risk: float,
    layout_confidence: float,
    timing_fit: float,
    config: PipelineConfig,
) -> float:
    fit_score = 1.0 if family_name != _CAPTION_FAMILY_LIBRARY["unresolved_or_ambiguous_action"]["family"] or event_type == "unresolved_or_ambiguous_action" else 0.75
    repetition_avoidance = 1.0 - repetition_risk
    score = (
        0.35 * truth_safety
        + 0.20 * fit_score
        + 0.15 * variation_quality
        + 0.15 * repetition_avoidance
        + 0.075 * layout_confidence
        + 0.075 * timing_fit
    )
    if repetition_risk >= config.caption_repetition_warning_threshold:
        score -= 0.08
    return _clamp(score)


def _build_caption_intelligence_rationale(
    *,
    truth_downgrade_applied: bool,
    fallback_applied: bool,
    event_type: str,
    family_name: str,
    repetition_risk: float,
) -> str:
    parts = []
    if truth_downgrade_applied:
        parts.append("Unsafe factual wording downgraded to a safe family phrase.")
    else:
        parts.append("Deterministic safe phrase family applied for event-type fit.")
    if fallback_applied:
        parts.append("Nonempty text guarantee applied a safe fallback phrase.")
    parts.append(f"Event type {event_type} mapped to family {family_name}.")
    if repetition_risk >= 0.01:
        parts.append(f"Repetition risk measured at {repetition_risk:.2f}.")
    return " ".join(parts)


def _safe_mean(values: list[float]) -> float:
    cleaned = [float(value) for value in values if value is not None]
    if not cleaned:
        return 0.0
    return sum(cleaned) / len(cleaned)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))
