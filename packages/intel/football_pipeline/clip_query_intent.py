"""
RG-Q2 — Clip Query Intent Parser

Classifies user queries into actionable intents:
- retrieval: standard clip search
- long_form_request: request for highlight video generation
- unsupported: query cannot be fulfilled with current signals

Critical rule: If unsure, return unsupported with honest message.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


# Intent classification patterns
_LONG_FORM_INDICATORS = [
    r"\b(make|create|build|generate|compile)\b.*\b(highlight|recap|reel|video|compilation|montage)\b",
    r"\b(highlight|recap|reel|compilation)\b.*\b(video|clip)\b",
    r"\b\d+\s*(min|minute)\b.*\b(highlight|recap|reel|video)\b",
    r"\b(make|create|build|generate)\b.*\b\d+\s*(min|minute)\b",
    r"\b(highlights?|recaps?)\b.*\b(only|just)\b",
    r"\b(best|all)\b.*\b(highlights?|moments?)\b",
    r"\bgoalkeeper\b.*\b(highlights?|saves?|compilation)\b",
    r"\b(highlights?|recap)\b.*\b(goalkeeper|keeper|saves?)\b",
    r"\b(full|complete)\b.*\b(highlight|recap)\b",
    r"\b(highlight|recap)\b.*\b(video|reel)\b",
]

_RETRIEVAL_INDICATORS = [
    r"\b(show|find|get|list|display)\b.*\b(goals?|saves?|dribbles?|crosses?|clearances?|touches?|chances?)\b",  # "show me goals"
    r"\b(all|every)\s*(goals?|saves?|dribbles?|crosses?|clearances?|touches?|best|chances?)\b",  # "all goals"
    r"\b(goals?|saves?|dribbles?|crosses?|clearances?|chances?)\b.*\b(after|from|before)\b.*\b\d+\s*(min|minute)\b",
    r"\b(first|second|third|fourth|fifth)\s*(goals?|saves?|dribbles?)\b",
    r"\b\d+(st|nd|rd|th)\s*(goals?|saves?|dribbles?)\b",
    r"\b(best|top)\s*(goals?|saves?|dribbles?|moments?|chances?)\b",
    r"\b(buildup|build.?up)\b",  # "buildup" alone is enough for retrieval
    r"\b(goals?|saves?|dribbles?|chances?)\b",  # Simplified - any mention of event types (with plurals)
]

# Event type mapping for retrieval queries
_EVENT_QUERY_MAP = {
    "save": "likely_save_like_aftermath",
    "saves": "likely_save_like_aftermath",
    "keeper save": "likely_save_like_aftermath",
    "goal": "likely_goal_moment",
    "goals": "likely_goal_moment",
    "dribble": "likely_dribble_breakthrough",
    "dribbles": "likely_dribble_breakthrough",
    "cross": "likely_cross_like_delivery",
    "crosses": "likely_cross_like_delivery",
    "cutback": "likely_cutback_or_final_pass",
    "cutbacks": "likely_cutback_or_final_pass",
    "clearance": "likely_clearance_or_reset_touch",
    "clearances": "likely_clearance_or_reset_touch",
    "chance": "likely_shot_like_action",
    "chances": "likely_shot_like_action",
}

# Variant preference detection
_VARIANT_PREFERENCE = {
    "high_impact": [
        r"\b(best|top|most)\b",
        r"\b(impact|aggressive|exciting|dramatic)\b",
        r"\b(tight|fast|quick)\b",
        r"\b(goal|climax|turning.?point)\b",
    ],
    "narrative_balanced": [
        r"\b(balanced|smooth|even|full)\b",
        r"\b(story|flow|narrative|complete)\b",
        r"\b(recap|summary|overview)\b",
    ],
}


@dataclass
class ParsedQueryIntent:
    """Result of intent classification."""
    raw_query: str
    normalized_query: str
    intent_type: str  # "retrieval" | "long_form_request" | "unsupported"
    confidence: float  # 0.0 to 1.0
    requested_event_types: list[str]
    actor_focus: str | None
    phase: str | None
    minute_threshold: int | None
    ordinal_reference: int | None
    target_duration_sec: float | None
    variant_preference: str | None
    suggested_actions: list[dict[str, Any]]
    honest_message: str | None
    reasons: list[str]
    limitations: list[str]  # Added for consistency


def parse_query_intent(query: str) -> ParsedQueryIntent:
    """
    Parse a user query into structured intent.
    
    Returns ParsedQueryIntent with:
    - intent_type: retrieval | long_form_request | unsupported
    - suggested_actions: UI actions to show
    - honest_message: fallback message if unsupported
    """
    normalized = " ".join((query or "").strip().lower().split())
    
    # Step 1: Classify intent type
    intent_type, confidence, reasons = _classify_intent(normalized)
    
    # Step 2: Extract structured signals
    event_types = _extract_event_types(normalized)
    actor_focus = _extract_actor_focus(normalized)
    phase = _extract_phase(normalized)
    minute_threshold = _extract_minute_threshold(normalized)
    ordinal_reference = _extract_ordinal_reference(normalized)
    target_duration = _extract_target_duration(normalized) if intent_type == "long_form_request" else None
    variant_pref = _extract_variant_preference(normalized) if intent_type == "long_form_request" else None
    
    # Step 3: Generate suggested actions based on intent
    suggested_actions = _generate_suggested_actions(
        intent_type, confidence, event_types, actor_focus, phase, target_duration
    )
    
    # Step 4: Generate honest fallback message if needed
    honest_message = _generate_honest_message(intent_type, confidence, normalized)
    
    return ParsedQueryIntent(
        raw_query=query,
        normalized_query=normalized,
        intent_type=intent_type,
        confidence=confidence,
        requested_event_types=event_types,
        actor_focus=actor_focus,
        phase=phase,
        minute_threshold=minute_threshold,
        ordinal_reference=ordinal_reference,
        target_duration_sec=target_duration,
        variant_preference=variant_pref,
        suggested_actions=suggested_actions,
        honest_message=honest_message,
        reasons=reasons,
        limitations=[],  # Can be populated based on query analysis
    )


def _classify_intent(normalized: str) -> tuple[str, float, list[str]]:
    """
    Classify intent with confidence score.
    
    Returns (intent_type, confidence, reasons)
    """
    reasons: list[str] = []
    
    # Check for long-form indicator FIRST (higher priority when both match)
    long_form_score = 0.0
    for pattern in _LONG_FORM_INDICATORS:
        if re.search(pattern, normalized):
            long_form_score += 0.4
            reasons.append(f"Long-form indicator matched: {pattern}")
    
    if long_form_score >= 0.4:
        return ("long_form_request", min(long_form_score, 1.0), reasons)
    
    # Check for retrieval indicator SECOND
    retrieval_score = 0.0
    for pattern in _RETRIEVAL_INDICATORS:
        if re.search(pattern, normalized):
            retrieval_score += 0.35
            reasons.append(f"Retrieval indicator matched: {pattern}")
    
    # Check for explicit event type mentions
    for phrase in _EVENT_QUERY_MAP.keys():
        if phrase in normalized:
            retrieval_score += 0.3
            reasons.append(f"Event type mention: {phrase}")
            break
    
    if retrieval_score >= 0.35:
        return ("retrieval", min(retrieval_score, 1.0), reasons)
    
    # Low confidence - return unsupported
    if len(normalized.split()) < 3:
        return ("unsupported", 0.0, ["Query too short or ambiguous"])
    
    # Check if it's a vague request that might be long-form
    vague_indicators = [
        r"\b(show|give|get)\b.*\b(me|highlights|best)\b",
        r"\b(best|top)\b.*\b(moments|plays|actions)\b",
    ]
    
    for pattern in vague_indicators:
        if re.search(pattern, normalized):
            return ("unsupported", 0.3, [f"Vague request detected, might need long-form but uncertain"])
    
    return ("unsupported", 0.2, ["No clear intent pattern detected"])


def _extract_event_types(normalized: str) -> list[str]:
    """Extract requested event types from query."""
    event_types: list[str] = []
    for phrase, event_type in _EVENT_QUERY_MAP.items():
        if phrase in normalized and event_type not in event_types:
            event_types.append(event_type)
    return event_types


def _extract_actor_focus(normalized: str) -> str | None:
    """Detect if query focuses on specific actor type."""
    if "goalkeeper" in normalized or "keeper" in normalized:
        return "goalkeeper"
    if "striker" in normalized or "forward" in normalized:
        return "striker"
    if "defender" in normalized or "defense" in normalized:
        return "defender"
    if "midfield" in normalized or "midfielder" in normalized:
        return "midfielder"
    return None


def _extract_phase(normalized: str) -> str | None:
    """Detect if query references a specific match phase."""
    if "buildup" in normalized or "build up" in normalized:
        return "buildup"
    if "final third" in normalized:
        return "final_third"
    if "second half" in normalized:
        return "second_half"
    if "first half" in normalized:
        return "first_half"
    if "late" in normalized or "closing" in normalized:
        return "closing"
    return None


def _extract_minute_threshold(normalized: str) -> int | None:
    """Extract minute threshold from query (e.g., 'after 70 minutes')."""
    match = re.search(r"(?:after|from)\s+(\d{1,3})(?:st|nd|rd|th)?\s*(?:minute|minutes|min)?", normalized)
    if not match:
        return None
    return int(match.group(1))


def _extract_ordinal_reference(normalized: str) -> int | None:
    """Extract ordinal goal/save reference (e.g., 'third goal')."""
    ordinal_map = {
        "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
    }
    
    digit_match = re.search(r"\b(\d+)(?:st|nd|rd|th)\s+(goal|save|dribble)\b", normalized)
    if digit_match:
        return int(digit_match.group(1))
    
    for word, value in ordinal_map.items():
        if f"{word} goal" in normalized or f"{word} save" in normalized:
            return value
    
    return None


def _extract_target_duration(normalized: str) -> float | None:
    """Extract target duration for long-form requests (e.g., '10 minute recap')."""
    # Match patterns like "10 min", "10 minute", "8-minute"
    match = re.search(r"(\d{1,2})\s*(?:min|minute|mins)", normalized)
    if match:
        minutes = int(match.group(1))
        if 3 <= minutes <= 15:  # Valid range for long-form
            return minutes * 60.0
    return None


def _extract_variant_preference(normalized: str) -> str | None:
    """Detect if user prefers high-impact or balanced variant."""
    for variant, patterns in _VARIANT_PREFERENCE.items():
        for pattern in patterns:
            if re.search(pattern, normalized):
                return variant
    return None


def _generate_suggested_actions(
    intent_type: str,
    confidence: float,
    event_types: list[str],
    actor_focus: str | None,
    phase: str | None,
    target_duration: float | None,
) -> list[dict[str, Any]]:
    """Generate suggested UI actions based on parsed intent."""
    actions: list[dict[str, Any]] = []
    
    if intent_type == "retrieval":
        actions.append({
            "action_type": "retrieve_clips",
            "label": "Search Clips",
            "description": "Find matching clips from indexed events",
            "endpoint": "/api/v1/query-clips",
            "method": "POST",
            "enabled": True,
        })
        
        if event_types:
            actions.append({
                "action_type": "export_selected",
                "label": "Export Selected",
                "description": "Export matching clips as individual files",
                "endpoint": "/api/v1/export-clips",
                "method": "POST",
                "enabled": True,
            })
    
    elif intent_type == "long_form_request":
        variant = "narrative_balanced"
        if target_duration:
            actions.append({
                "action_type": "generate_long_form",
                "label": f"Generate {int(target_duration / 60)}min Highlight",
                "description": "Create a long-form highlight video from matched clips",
                "endpoint": "/api/v1/generate-long-form",
                "method": "POST",
                "payload": {
                    "target_duration_sec": target_duration,
                    "variant": "narrative_balanced",
                },
                "enabled": confidence >= 0.5,
            })
        
        # Always offer both variants if confidence is reasonable
        if confidence >= 0.5:
            actions.append({
                "action_type": "generate_long_form_high_impact",
                "label": "Generate High Impact Variant",
                "description": "Create a more aggressive highlight video",
                "endpoint": "/api/v1/generate-long-form",
                "method": "POST",
                "payload": {
                    "target_duration_sec": target_duration or 480.0,
                    "variant": "high_impact",
                },
                "enabled": True,
            })
        
        actions.append({
            "action_type": "save_as_playlist",
            "label": "Save as Playlist",
            "description": "Save matched clips as a reusable playlist",
            "endpoint": "/api/v1/save-playlist",
            "method": "POST",
            "enabled": True,
        })
    
    elif intent_type == "unsupported":
        actions.append({
            "action_type": "try_simpler_query",
            "label": "Try Simpler Query",
            "description": "Try searching for specific event types like 'goals' or 'saves'",
            "enabled": True,
        })
        actions.append({
            "action_type": "view_all_clips",
            "label": "View All Indexed Clips",
            "description": "Browse all available clips from this match",
            "endpoint": "/api/v1/all-clips",
            "method": "GET",
            "enabled": True,
        })
    
    return actions


def _generate_honest_message(intent_type: str, confidence: float, normalized: str) -> str | None:
    """Generate honest fallback message when intent is unclear."""
    if intent_type == "unsupported":
        if confidence < 0.3:
            return (
                "This request requires signals not fully indexed yet. "
                "Try searching for specific event types like 'goals', 'saves', or 'dribbles'."
            )
        elif confidence < 0.5:
            return (
                "I'm not confident I can fulfill this request accurately. "
                "You can try 'show me all goals' or 'buildup to third goal' for better results."
            )
        else:
            return (
                "This query is partially supported but may not match exactly what you're looking for. "
                "Results will be best-effort based on available indexed events."
            )
    return None
