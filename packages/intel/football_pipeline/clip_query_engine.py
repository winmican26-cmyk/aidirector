from __future__ import annotations

import re
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .clip_query_intent import parse_query_intent


_ORDINAL_WORDS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
}

_EVENT_QUERY_MAP = {
    # Goals
    "goal": "likely_goal_moment",
    "goals": "likely_goal_moment",
    "score": "likely_goal_moment",
    "scored": "likely_goal_moment",
    # Saves
    "save": "likely_save_like_aftermath",
    "saves": "likely_save_like_aftermath",
    "keeper save": "likely_save_like_aftermath",
    "goalkeeper save": "likely_save_like_aftermath",
    "punch": "likely_keeper_punch_or_claim",
    "keeper punch": "likely_keeper_punch_or_claim",
    # Shots
    "shot": "likely_shot_like_action",
    "shots": "likely_shot_like_action",
    "shot on target": "likely_shot_like_action",
    # Dribbles
    "dribble": "likely_dribble_breakthrough",
    "dribbles": "likely_dribble_breakthrough",
    "skill move": "likely_dribble_breakthrough",
    "skill": "likely_dribble_breakthrough",
    # Assists / crosses / cutbacks
    "assist": "likely_cutback_or_final_pass",
    "assists": "likely_cutback_or_final_pass",
    "cross": "likely_cross_like_delivery",
    "crosses": "likely_cross_like_delivery",
    "cutback": "likely_cutback_or_final_pass",
    "cutbacks": "likely_cutback_or_final_pass",
    # Tackles
    "tackle": "likely_tackle_action",
    "tackles": "likely_tackle_action",
    "sliding tackle": "likely_tackle_action",
    "foul": "likely_foul_or_hard_tackle",
    "fouls": "likely_foul_or_hard_tackle",
    "hard tackle": "likely_foul_or_hard_tackle",
    "challenge": "likely_tackle_action",
    # Aerial
    "header": "likely_aerial_contest",
    "headers": "likely_aerial_contest",
    "aerial": "likely_aerial_contest",
    "aerial duel": "likely_aerial_contest",
    "heading": "likely_aerial_contest",
    # Set pieces
    "free kick": "likely_free_kick_restart",
    "free kicks": "likely_free_kick_restart",
    "corner": "likely_corner_kick_restart",
    "corners": "likely_corner_kick_restart",
    "corner kick": "likely_corner_kick_restart",
    "penalty": "likely_penalty_kick",
    "penalties": "likely_penalty_kick",
    "penalty kick": "likely_penalty_kick",
    "spot kick": "likely_penalty_kick",
    "throw in": "likely_throw_in_restart",
    "throw-in": "likely_throw_in_restart",
    "goal kick": "likely_goal_kick_restart",
    "goal kicks": "likely_goal_kick_restart",
    # Cards
    "yellow card": "likely_yellow_card_moment",
    "yellow": "likely_yellow_card_moment",
    "booking": "likely_yellow_card_moment",
    "red card": "likely_red_card_moment",
    "red": "likely_red_card_moment",
    "sending off": "likely_red_card_moment",
    "sent off": "likely_red_card_moment",
    "card": "likely_yellow_card_moment",
    # Misc
    "clearance": "likely_clearance_or_reset_touch",
    "clearances": "likely_clearance_or_reset_touch",
    "scramble": "likely_scramble_box_action",
    "touch": "touch",
    "touches": "touch",
}

_QUERY_EXPANSION_MAP = {
    "big chances": {
        "terms": ["likely_goal_moment", "likely_shot_like_action", "likely_save_like_aftermath", "likely_dribble_breakthrough", "likely_penalty_kick"],
        "family": "attacking_threat",
        "rationale": "Expanding 'big chances' into shots, goals, saves, dribbles, and penalties."
    },
    "best attacking moments": {
        "terms": ["likely_goal_moment", "likely_shot_like_action", "likely_dribble_breakthrough", "likely_cross_like_delivery", "likely_cutback_or_final_pass", "likely_penalty_kick"],
        "family": "attacking_threat",
        "rationale": "Mapping attacking intent to high-leverage forward actions."
    },
    "best plays": {
        "terms": ["likely_goal_moment", "likely_dribble_breakthrough", "likely_save_like_aftermath", "likely_tackle_action", "likely_aerial_contest"],
        "family": "high_impact",
        "rationale": "Expanding to all high-impact events across roles."
    },
    "defensive moments": {
        "terms": ["likely_tackle_action", "likely_foul_or_hard_tackle", "likely_save_like_aftermath", "likely_keeper_punch_or_claim", "likely_aerial_contest", "likely_clearance_or_reset_touch"],
        "family": "defensive",
        "rationale": "Mapping defensive intent to tackles, saves, aerial duels, and clearances."
    },
    "set pieces": {
        "terms": ["likely_corner_kick_restart", "likely_free_kick_restart", "likely_penalty_kick"],
        "family": "set_piece",
        "rationale": "Expanding set pieces to corners, free kicks, and penalties."
    },
    "cards": {
        "terms": ["likely_yellow_card_moment", "likely_red_card_moment"],
        "family": "discipline",
        "rationale": "Expanding cards to yellow and red card events."
    },
    "recap": {
        "terms": ["long_form_request"],
        "family": "summary",
        "rationale": "Recap implies a long-form highlights request."
    },
}


@dataclass
class ParsedClipQuery:
    raw_query: str
    normalized_query: str
    intent_label: str
    requested_event_types: list[str]
    actor_focus: str | None
    phase: str | None
    minute_threshold: int | None
    ordinal_reference: int | None
    wants_all: bool
    wants_best: bool
    confidence: str
    pre_buffer_sec: int | None
    post_buffer_sec: int | None
    reasons: list[str]
    limitations: list[str]
    # RG-Q4 Fields
    expanded_terms: list[str]
    expansion_family: str | None
    expansion_confidence: float
    expansion_rationale: str | None
    closest_supported_concepts: list[str]
    fallback_used: bool
    fallback_reason: str | None
    generation_enabled: bool
    generation_block_reason: str | None
    upgrade_prompt_reason: str | None
    query_result_quality_tier: str  # high, medium, low, unsupported


def run_clip_query(
    query: str,
    clips: list[dict[str, Any]],
    event_summary: dict[str, Any] | None = None,
    review_summary: dict[str, Any] | None = None,
    mode: str = "short",
) -> dict[str, Any]:
    """
    RG-Q2: Enhanced clip query with intent classification and action suggestions.
    
    Returns:
    - intent_type: retrieval | long_form_request | unsupported
    - results: ranked clips (for retrieval) or empty (for unsupported)
    - suggested_actions: UI actions to show
    - honest_message: fallback message if unsupported
    """
    parsed = parse_clip_query(query)
    
    # RG-Q2: Parse intent for action classification
    intent_analysis = parse_query_intent(query)
    
    documents = build_clip_query_documents(clips, event_summary or {}, review_summary or {})
    ranked = [] if parsed.query_result_quality_tier == "unsupported" else rank_clip_documents(parsed, documents)

    strong_count = sum(1 for item in ranked if item["confidence"] in {"high", "medium"})
    overall_confidence = parsed.confidence
    if not ranked:
        overall_confidence = "low"
    elif strong_count >= 3 and parsed.confidence != "low":
        overall_confidence = "high"
    elif strong_count >= 1 and parsed.confidence == "low":
        overall_confidence = "medium"

    limit = 12
    if parsed.wants_all:
        limit = 20
    elif parsed.phase == "buildup":
        limit = 4
    return {
        "query": query,
        "normalized_query": parsed.normalized_query,
        "intent": {
            "intent_type": intent_analysis.intent_type,
            "intent_label": parsed.intent_label,
            "requested_event_types": parsed.requested_event_types,
            "actor_focus": parsed.actor_focus,
            "phase": parsed.phase,
            "minute_threshold": parsed.minute_threshold,
            "ordinal_reference": parsed.ordinal_reference,
            "pre_buffer_sec": parsed.pre_buffer_sec,
            "post_buffer_sec": parsed.post_buffer_sec,
            "wants_all": parsed.wants_all,
            "wants_best": parsed.wants_best,
            "confidence": parsed.confidence,
            "reasons": parsed.reasons,
            "limitations": parsed.limitations,
            # RG-Q4 Intent Fields
            "expanded_terms": parsed.expanded_terms,
            "expansion_family": parsed.expansion_family,
            "expansion_confidence": parsed.expansion_confidence,
            "closest_supported_concepts": parsed.closest_supported_concepts,
            "generation_enabled": parsed.generation_enabled,
            "generation_block_reason": parsed.generation_block_reason,
            "upgrade_prompt_reason": parsed.upgrade_prompt_reason,
        },
        "results": ranked[:limit],
        "suggested_actions": _refine_suggested_actions(intent_analysis.suggested_actions, mode),
        "suggestion_chips": _generate_suggestion_chips(parsed, documents, mode), 
        "honest_message": intent_analysis.honest_message,
        "summary": {
            "overall_confidence": overall_confidence,
            "result_count": len(ranked[:limit]),
            "strong_match_count": strong_count,
            "message": build_query_summary_message(parsed, ranked[:limit]),
            "query_result_quality_tier": parsed.query_result_quality_tier,
            "fallback_used": parsed.fallback_used,
            "fallback_reason": parsed.fallback_reason,
        },
    }


def log_query_execution(job_id: str, workspace_dir: Path, response: dict[str, Any]):
    # RG-Q4 Observability Artifact
    log_file = workspace_dir / job_id / "query_log.json"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    
    entry = {
        "timestamp": time.time(),
        "query": response["query"],
        "intent_type": response["intent"]["intent_type"],
        "quality_tier": response["summary"]["query_result_quality_tier"],
        "fallback_used": response["summary"]["fallback_used"],
        "expansion": {
            "family": response["intent"]["expansion_family"],
            "terms": response["intent"]["expanded_terms"],
        },
        "suggestion_count": len(response.get("suggestion_chips", [])),
        "result_count": response["summary"]["result_count"]
    }
    
    existing = []
    if log_file.exists():
        try:
            with open(log_file, "r") as f:
                existing = json.load(f)
        except:
            pass
            
    existing.append(entry)
    with open(log_file, "w") as f:
        json.dump(existing, f, indent=2)


def parse_clip_query(query: str) -> ParsedClipQuery:
    normalized = " ".join((query or "").strip().lower().split())
    tokens = _tokenize(normalized)
    requested_event_types: list[str] = []
    reasons: list[str] = []
    limitations: list[str] = []

    for phrase, event_type in _EVENT_QUERY_MAP.items():
        if _contains_phrase(normalized, phrase) and event_type not in requested_event_types:
            requested_event_types.append(event_type)

    actor_focus = None
    if "goalkeeper" in normalized or "keeper" in normalized:
        actor_focus = "goalkeeper"
        reasons.append("Goalkeeper focus detected from the query text.")

    phase = None
    if "buildup" in normalized or "build up" in normalized:
        phase = "buildup"
        reasons.append("Build-up intent detected.")
    elif "final third" in normalized:
        phase = "final_third"
        reasons.append("Final-third location requested.")

    minute_threshold = _extract_minute_threshold(normalized)
    if minute_threshold is not None:
        reasons.append(f"Time filter detected after minute {minute_threshold}.")

    ordinal_reference = _extract_ordinal_reference(normalized)
    if ordinal_reference is not None:
        reasons.append(f"Ordinal reference detected: #{ordinal_reference}.")
        limitations.append("Goal order is inferred from indexed goal-like clips, not a fully verified event timeline.")

    pre_buffer_sec = _extract_buffer_pre(normalized)
    if pre_buffer_sec is not None:
        reasons.append(f"Pre-event buffer requested: {pre_buffer_sec}s.")

    post_buffer_sec = _extract_buffer_post(normalized)
    if post_buffer_sec is not None:
        reasons.append(f"Post-event buffer requested: {post_buffer_sec}s.")

    # RG-Q4 Expansion & Enhancement
    expansion = _expand_query(normalized)
    requested_event_types.extend(expansion["terms"])
    requested_event_types = list(set(requested_event_types)) # De-duplicate
    
    reasons.extend(expansion["reasons"])
    
    wants_all = _contains_phrase(normalized, "all") or _contains_phrase(normalized, "every") or "show me all" in normalized or "show me every" in normalized
    wants_best = "best" in tokens or "top" in tokens

    confidence = "high"
    if actor_focus == "goalkeeper":
        limitations.append("Player-specific attribution is limited in the current index.")
        confidence = "medium"
    if "touch" in requested_event_types:
        limitations.append("Touch-level events are not explicitly indexed yet.")
        confidence = "low"
    if phase == "final_third":
        limitations.append("Final-third location is inferred from clip labels, not spatial tracking.")
        confidence = "low"
    if ordinal_reference is not None and confidence == "high":
        confidence = "medium"
    
    # RG-Q4 Result Quality Tiering
    quality_tier = "high"
    if confidence == "low" or not requested_event_types:
        quality_tier = "low"
    elif confidence == "medium":
        quality_tier = "medium"
        
    if not requested_event_types and phase is None and minute_threshold is None:
        limitations.append("The query did not map cleanly to a strong indexed event type.")
        quality_tier = "unsupported"

    intent_label = "general_search"
    if phase == "buildup":
        intent_label = "buildup_retrieval"
    elif requested_event_types:
        intent_label = "event_type_retrieval"
    elif minute_threshold is not None:
        intent_label = "time_filtered_retrieval"

    return ParsedClipQuery(
        raw_query=query,
        normalized_query=normalized,
        intent_label=intent_label,
        requested_event_types=requested_event_types,
        actor_focus=actor_focus,
        phase=phase,
        minute_threshold=minute_threshold,
        ordinal_reference=ordinal_reference,
        pre_buffer_sec=pre_buffer_sec,
        post_buffer_sec=post_buffer_sec,
        wants_all=wants_all,
        wants_best=wants_best,
        confidence=confidence,
        reasons=reasons,
        limitations=limitations,
        # RG-Q4 Fields
        expanded_terms=expansion["terms"],
        expansion_family=expansion["family"],
        expansion_confidence=expansion["confidence"],
        expansion_rationale=expansion["rationale"],
        closest_supported_concepts=expansion["closest_supported"],
        fallback_used=expansion["fallback_used"],
        fallback_reason=expansion["fallback_reason"],
        generation_enabled=quality_tier in {"high", "medium"},
        generation_block_reason=None if quality_tier in {"high", "medium"} else "Query confidence too low for automated generation.",
        upgrade_prompt_reason=None, # Populated later if needed
        query_result_quality_tier=quality_tier,
    )


def _expand_query(normalized_query: str) -> dict[str, Any]:
    expanded = {
        "terms": [],
        "family": None,
        "confidence": 1.0,
        "rationale": None,
        "reasons": [],
        "closest_supported": [],
        "fallback_used": False,
        "fallback_reason": None,
    }
    
    for fuzzy_phrase, config in _QUERY_EXPANSION_MAP.items():
        if fuzzy_phrase in normalized_query:
            expanded["terms"].extend(config["terms"])
            expanded["family"] = config["family"]
            expanded["rationale"] = config["rationale"]
            expanded["reasons"].append(f"Expanded fuzzy term '{fuzzy_phrase}' to: {', '.join(config['terms'])}")
            expanded["confidence"] = 0.85
    
    if expanded["terms"]:
        expanded["closest_supported"] = list(set(expanded["terms"]))
        return expanded

    # Graceful Fallback mapping for unsupported but related terms
    fallback_map = {
        "threat": (["likely_shot_like_action", "likely_goal_moment"], "Mapped threat to shots/goals"),
        "danger": (["likely_shot_like_action", "likely_goal_moment", "likely_dribble_breakthrough"], "Mapped danger to shots/goals/dribbles"),
        "attack": (["likely_shot_like_action", "likely_dribble_breakthrough", "likely_cross_like_delivery"], "Mapped attack to offensive actions"),
        "defense": (["likely_save_like_aftermath", "likely_clearance_or_reset_touch"], "Mapped defense to keeper/clearances"),
        "top": (["likely_goal_moment", "likely_shot_like_action"], "Defaulting 'top' moments to scoring actions"),
    }
    
    for key, (terms, reason) in fallback_map.items():
        if key in normalized_query:
            expanded["terms"] = terms
            expanded["fallback_used"] = True
            expanded["fallback_reason"] = reason
            expanded["closest_supported"] = terms
            expanded["confidence"] = 0.6
            expanded["reasons"].append(f"Fallback matched for '{key}': {reason}")
            break
            
    return expanded


def _generate_suggestion_chips(
    parsed: ParsedClipQuery, 
    documents: list[dict[str, Any]], 
    mode: str
) -> list[str]:
    # RG-Q4 Suggestions based on state and availability
    chips = []
    
    # 1. Base Essentials
    chips.extend(["all goals", "big chances"])
    
    # 2. Mode-aware
    if mode == "short":
        chips.append("dribbles")
        chips.append("keeper saves")
    else:
        chips.append("10 min recap")
        chips.append("best attacking moments")
        
    # 3. Data-driven (Ordinals)
    goal_count = sum(1 for d in documents if d.get("goal_sequence_index"))
    if goal_count >= 2:
        chips.append(f"2nd goal + 10s pre + 20s post")
        
    # 4. Weakness-driven
    if parsed.query_result_quality_tier in {"low", "unsupported"}:
        chips.insert(0, "show me all goals")
        
    return chips[:6]


def build_clip_query_documents(
    clips: list[dict[str, Any]],
    event_summary: dict[str, Any],
    review_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    event_lookup = {
        str(item.get("candidate_key") or ""): item
        for item in event_summary.get("events", []) or []
        if item.get("candidate_key")
    }
    review_lookup = {
        str(item.get("candidate_key") or ""): item
        for item in review_summary.get("review_entries", []) or []
        if item.get("candidate_key")
    }

    ordered = sorted(
        clips,
        key=lambda item: (
            float(item.get("source_start_sec", 0.0) or 0.0),
            str(item.get("candidate_key") or ""),
        ),
    )

    goal_like_order: list[str] = []
    for clip in ordered:
        candidate_key = str(clip.get("candidate_key") or "")
        signal_text = _build_signal_text(clip, event_lookup.get(candidate_key), review_lookup.get(candidate_key))
        if "likely_goal_moment" in signal_text or "goal" in signal_text:
            goal_like_order.append(candidate_key)

    documents: list[dict[str, Any]] = []
    for index, clip in enumerate(ordered):
        candidate_key = str(clip.get("candidate_key") or "")
        event_entry = event_lookup.get(candidate_key, {})
        review_entry = review_lookup.get(candidate_key, {})
        signal_text = _build_signal_text(clip, event_entry, review_entry)
        documents.append({
            "candidate_key": candidate_key,
            "clip": clip,
            "signal_text": signal_text,
            "sequence_index": index,
            "goal_sequence_index": goal_like_order.index(candidate_key) + 1 if candidate_key in goal_like_order else None,
            "event_label": (
                str(event_entry.get("event_type_label") or "")
                or str(review_entry.get("event_type_label") or "")
                or str(clip.get("event_type") or "")
            ),
            "review_state": str(review_entry.get("review_state") or ""),
            "source_start_sec": float(clip.get("source_start_sec", 0.0) or 0.0),
            "source_end_sec": float(clip.get("source_end_sec", 0.0) or 0.0),
        })
    return documents


def rank_clip_documents(parsed: ParsedClipQuery, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    target_sequence = _resolve_target_goal_sequence(parsed, documents)

    for document in documents:
        score = 0.0
        match_reasons: list[str] = []
        limitations = list(parsed.limitations)
        signal_text = str(document.get("signal_text") or "")
        signal_tokens = _tokenize(signal_text)
        event_label = str(document.get("event_label") or "")

        for requested_event in parsed.requested_event_types:
            if requested_event == "touch":
                if parsed.actor_focus == "goalkeeper" and (
                    "keeper" in signal_text or "goalkeeper" in signal_text or "save" in signal_text
                ):
                    score += 0.2
                    match_reasons.append("Loose goalkeeper-related match from current captions/labels.")
                continue
            if requested_event in signal_text or requested_event in event_label:
                score += 0.55
                match_reasons.append(f"Matched indexed event type: {requested_event.replace('_', ' ')}.")
            elif requested_event == "likely_goal_moment" and "goal" in signal_text:
                score += 0.4
                match_reasons.append("Matched goal-like clip metadata.")
            elif requested_event == "likely_save_like_aftermath" and "save" in signal_text:
                score += 0.4
                match_reasons.append("Matched save-like text in clip metadata.")

        if parsed.minute_threshold is not None:
            clip_minute = document["source_start_sec"] / 60.0
            if clip_minute >= parsed.minute_threshold:
                score += 0.25
                match_reasons.append(f"Clip starts after minute {parsed.minute_threshold}.")
            else:
                score -= 0.15

        if parsed.phase == "buildup" and target_sequence is not None:
            goal_index = document.get("goal_sequence_index")
            seq_index = document.get("sequence_index")
            target_doc = next((item for item in documents if item.get("goal_sequence_index") == target_sequence), None)
            if target_doc is not None:
                delta = target_doc["sequence_index"] - seq_index
                if 0 <= delta <= 2:
                    score += 0.6 - (delta * 0.12)
                    match_reasons.append("Clip sits inside the build-up window before the referenced goal.")
                elif goal_index == target_sequence:
                    score += 0.15
                    match_reasons.append("Referenced goal clip included for context.")

        if parsed.ordinal_reference is not None and document.get("goal_sequence_index") == parsed.ordinal_reference:
            score += 0.35
            match_reasons.append(f"Matched ordinal reference #{parsed.ordinal_reference}.")

        query_terms = [term for term in _tokenize(parsed.normalized_query) if len(term) >= 3]
        lexical_hits = sum(1 for term in query_terms if term in signal_tokens)
        if lexical_hits:
            score += min(0.2, lexical_hits * 0.05)
            match_reasons.append(f"Matched {lexical_hits} query terms in clip metadata.")

        requires_grounded_match = bool(parsed.requested_event_types or parsed.phase or parsed.minute_threshold is not None or parsed.ordinal_reference is not None)
        if requires_grounded_match and not match_reasons:
            continue

        score += min(0.2, float(document["clip"].get("export_priority_score", 0.0) or 0.0) * 0.2)
        score += min(0.1, float(document["clip"].get("render_qc_score_v2", document["clip"].get("render_qc_score", 0.0)) or 0.0) * 0.1)

        if score <= 0:
            continue

        confidence = "low"
        if score >= 0.9 and parsed.confidence != "low":
            confidence = "high"
        elif score >= 0.45:
            confidence = "medium"

        results.append({
            "candidate_key": document["candidate_key"],
            "score": round(score, 3),
            "confidence": confidence,
            "match_reasons": match_reasons,
            "limitations": limitations,
            "source_start_sec": document["source_start_sec"],
            "source_end_sec": document["source_end_sec"],
            "event_label": event_label,
        })

    results.sort(key=lambda item: (item["score"], item["source_start_sec"]), reverse=True)
    return results


def build_query_summary_message(parsed: ParsedClipQuery, results: list[dict[str, Any]]) -> str:
    if not results:
        return "No strong indexed clips matched this request. Try a simpler event query or a broader time range."
    if parsed.confidence == "low":
        return "Results are weakly inferred from the current clip index. Treat these as suggestions, not exact semantic matches."
    if parsed.phase == "buildup":
        return "Showing clips near the referenced goal moment and ranking earlier context highest."
    if parsed.ordinal_reference is not None:
        return "Showing goal-like clips ranked by inferred event order. Treat ordinal retrieval as best effort from the current index."
    return "Showing ranked clip matches from the current indexed job artifacts."


def _resolve_target_goal_sequence(parsed: ParsedClipQuery, documents: list[dict[str, Any]]) -> int | None:
    if parsed.ordinal_reference is None:
        return None
    available = sorted(
        int(item["goal_sequence_index"])
        for item in documents
        if item.get("goal_sequence_index") is not None
    )
    if parsed.ordinal_reference in available:
        return parsed.ordinal_reference
    return None


def _build_signal_text(
    clip: dict[str, Any],
    event_entry: dict[str, Any] | None,
    review_entry: dict[str, Any] | None,
) -> str:
    parts = [
        str(clip.get("candidate_key") or ""),
        str(clip.get("event_type") or ""),
        str(clip.get("caption_text") or ""),
        str(clip.get("primary_caption_text") or ""),
        str(clip.get("secondary_caption_text") or ""),
        str(clip.get("final_render_rationale") or ""),
        str(clip.get("render_execution_rationale") or ""),
        str((event_entry or {}).get("event_type_label") or ""),
        str((review_entry or {}).get("event_type_label") or ""),
        str((review_entry or {}).get("review_state") or ""),
    ]
    return " ".join(part.strip().lower() for part in parts if part and part.strip())


def _extract_minute_threshold(normalized_query: str) -> int | None:
    match = re.search(r"(?:after|from)\s+(\d{1,3})(?:st|nd|rd|th)?\s*(?:minute|minutes|min)?", normalized_query)
    if not match:
        return None
    return int(match.group(1))


def _extract_ordinal_reference(normalized_query: str) -> int | None:
    digit_match = re.search(r"\b(\d+)(?:st|nd|rd|th)\s+goal\b", normalized_query)
    if digit_match:
        return int(digit_match.group(1))
    for word, value in _ORDINAL_WORDS.items():
        if f"{word} goal" in normalized_query:
            return value
    return None


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def _tokenize(text: str) -> list[str]:
    return [token for token in re.split(r"[^a-z0-9]+", text) if token]


def _refine_suggested_actions(actions: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    # RG-Q3: Filter actions based on SHORT vs LONG-FORM mode
    if mode == "short":
        # Keep retrieval and export
        return [a for a in actions if a.get("action_type") not in {"generate_long_form", "generate_long_form_high_impact"}]
    else:
        # Keep long-form generation primarily
        return actions


def _extract_buffer_pre(normalized_query: str) -> int | None:
    # Example: "5 seconds before", "10s pre", "3s buffer before"
    match = re.search(r"(\d{1,2})\s*(?:sec|seconds|s)?\s*(?:before|pre|buffer\s+before)", normalized_query)
    if not match:
        return None
    val = int(match.group(1))
    return min(60, val)  # RG-Q3 constraint: max buffer = 60s


def _extract_buffer_post(normalized_query: str) -> int | None:
    # Example: "40 seconds after", "20s post", "30s buffer after"
    match = re.search(r"(\d{1,2})\s*(?:sec|seconds|s)?\s*(?:after|post|buffer\s+after)", normalized_query)
    if not match:
        return None
    val = int(match.group(1))
    return min(60, val)  # RG-Q3 constraint: max buffer = 60s
