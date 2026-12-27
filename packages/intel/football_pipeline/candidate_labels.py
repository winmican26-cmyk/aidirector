from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def generate_candidate_labels(
    candidate_groups: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Generate human-readable labels for candidate identities.

    Takes candidate retrieval / discovery groups and produces a mapping
    from raw candidate_key to a human-readable label.  The raw key is
    kept intact for machine use; the label is an additional, easier-to-read
    alias.

    Labels follow the configured style and honesty mode:

    * roster candidate with strong confidence → "Side A #7"
    * roster candidate with moderate confidence → "Likely Side A #7"
    * side+cue fallback → "Side A cue 7"
    * weak / missing context → "Side A candidate 7"
    """
    if not config.candidate_labels_enabled:
        return {
            "candidate_labels": [],
            "blockers": [{"reason": "candidate_labels_disabled"}],
        }

    if not candidate_groups:
        return {
            "candidate_labels": [],
            "blockers": [{"reason": "no_candidate_groups_available"}],
        }

    label_entries: list[dict[str, Any]] = []

    for group in candidate_groups:
        candidate_key = str(group.get("candidate_key") or "")
        if not candidate_key:
            continue

        key_mode = str(group.get("key_mode") or "unknown")
        supporting_side = group.get("supporting_side")
        supporting_jersey_cue = group.get("supporting_jersey_cue")
        roster_candidate = group.get("supporting_roster_candidate")
        confidence_context = group.get("retrieval_confidence_context") or {}

        side_confidence = float(confidence_context.get("side_confidence", 0.0) or 0.0)
        jersey_confidence = float(confidence_context.get("jersey_cue_confidence", 0.0) or 0.0)

        label = _build_label(
            candidate_key=candidate_key,
            key_mode=key_mode,
            supporting_side=supporting_side,
            supporting_jersey_cue=supporting_jersey_cue,
            roster_candidate=roster_candidate,
            side_confidence=side_confidence,
            jersey_confidence=jersey_confidence,
            config=config,
        )
        label_confidence_mode = _classify_label_confidence(
            side_confidence=side_confidence,
            jersey_confidence=jersey_confidence,
            key_mode=key_mode,
        )
        label_rationale = _build_label_rationale(
            candidate_key=candidate_key,
            label=label,
            label_confidence_mode=label_confidence_mode,
            key_mode=key_mode,
            supporting_side=supporting_side,
            supporting_jersey_cue=supporting_jersey_cue,
            roster_candidate=roster_candidate,
            side_confidence=side_confidence,
            jersey_confidence=jersey_confidence,
        )

        label_entries.append({
            "candidate_key": candidate_key,
            "candidate_label": label,
            "label_confidence_mode": label_confidence_mode,
            "label_rationale": label_rationale,
            "supporting_side": supporting_side,
            "supporting_jersey_cue": supporting_jersey_cue,
            "supporting_roster_candidate": roster_candidate,
        })

    # Sort deterministically by candidate key for stability.
    label_entries.sort(key=lambda item: str(item.get("candidate_key") or ""))

    return {
        "candidate_labels": label_entries,
        "blockers": [],
    }


def _build_label(
    *,
    candidate_key: str,
    key_mode: str,
    supporting_side: Any,
    supporting_jersey_cue: Any,
    roster_candidate: dict[str, Any] | None,
    side_confidence: float,
    jersey_confidence: float,
    config: PipelineConfig,
) -> str:
    """Build a single human-readable label for a candidate."""
    side_str = str(supporting_side or "unknown")
    jersey_str = str(supporting_jersey_cue or "")

    # Use roster candidate display name if available and config allows it.
    roster_display_name = None
    if config.candidate_label_use_side_names_when_available and roster_candidate:
        roster_display_name = roster_candidate.get("display_name")

    # Determine the prefix / qualifier based on confidence and key mode.
    prefix = _confidence_prefix(side_confidence, jersey_confidence, key_mode, config)

    if roster_display_name and config.candidate_label_use_side_names_when_available:
        # Use the roster-provided display name directly.
        if prefix:
            return f"{prefix} {roster_display_name}"
        return roster_display_name

    # Build from side + jersey cue.
    if jersey_str and config.candidate_label_style == "compact":
        if prefix:
            return f"{prefix} #{jersey_str}"
        return f"{side_str} #{jersey_str}"

    # Default verbose style.
    if jersey_str:
        if key_mode == "side_plus_cue":
            if prefix:
                return f"{prefix} cue {jersey_str}"
            return f"{side_str} cue {jersey_str}"
        else:
            if prefix:
                return f"{prefix} #{jersey_str}"
            return f"{side_str} #{jersey_str}"

    # No jersey cue — fall back to candidate-only reference.
    fallback = config.candidate_label_fallback_mode or "candidate_ref"
    if fallback == "candidate_ref":
        # Extract the number/identifier from the raw key.
        ref = _extract_ref_from_key(candidate_key)
        if prefix:
            return f"{prefix} candidate {ref}"
        return f"{side_str} candidate {ref}"

    # Final fallback: just the raw key with a prefix.
    if prefix:
        return f"{prefix} ({candidate_key})"
    return candidate_key


def _confidence_prefix(
    side_confidence: float,
    jersey_confidence: float,
    key_mode: str,
    config: PipelineConfig,
) -> str:
    """Determine the human-readable confidence prefix."""
    if not config.candidate_label_include_likely_prefix:
        return ""

    if key_mode == "side_plus_cue":
        # Fallback mode — always qualify as "Likely".
        return "Likely"

    if side_confidence >= 0.85 and jersey_confidence >= 0.60:
        # Strong confidence — no prefix needed; use plain side name.
        return ""

    if side_confidence >= 0.70:
        return "Likely"

    if side_confidence >= 0.55:
        return "Possible"

    # Very weak — use "Candidate".
    return "Candidate"


def _classify_label_confidence(
    *,
    side_confidence: float,
    jersey_confidence: float,
    key_mode: str,
) -> str:
    """Classify the overall label confidence mode."""
    if key_mode == "side_plus_cue":
        if side_confidence >= 0.85:
            return "moderate"
        return "weak"

    if side_confidence >= 0.85 and jersey_confidence >= 0.60:
        return "strong"

    if side_confidence >= 0.70:
        return "moderate"

    return "weak"


def _build_label_rationale(
    *,
    candidate_key: str,
    label: str,
    label_confidence_mode: str,
    key_mode: str,
    supporting_side: Any,
    supporting_jersey_cue: Any,
    roster_candidate: dict[str, Any] | None,
    side_confidence: float,
    jersey_confidence: float,
) -> str:
    """Build a human-readable rationale for why this label was chosen."""
    parts: list[str] = []

    side_str = str(supporting_side or "unknown")
    jersey_str = str(supporting_jersey_cue or "")

    if key_mode == "roster_candidate" and roster_candidate:
        parts.append(f"Label '{label}' derived from roster candidate '{roster_candidate.get('candidate_id', candidate_key)}'")
        if roster_candidate.get("display_name"):
            parts.append(f"using display name '{roster_candidate['display_name']}'")
    elif key_mode == "side_plus_cue":
        parts.append(f"Label '{label}' derived from side + jersey cue fallback")
    else:
        parts.append(f"Label '{label}' derived from {key_mode} retrieval for key {candidate_key}")

    parts.append(f"(side_confidence={side_confidence:.3f}")
    if jersey_str:
        parts.append(f", jersey_cue={jersey_str}, jersey_confidence={jersey_confidence:.3f}")
    else:
        parts.append(f", no jersey cue")
    parts.append(f", confidence_mode={label_confidence_mode})")

    return " ".join(parts) + "."


def _extract_ref_from_key(candidate_key: str) -> str:
    """Extract the numeric/identifier portion from a raw candidate key."""
    # Examples: "side_a_7" -> "7", "side_a__cue_7" -> "7", "side_b_10" -> "10"
    parts = candidate_key.replace("__cue_", "_").split("_")
    # Take the last segment as the identifier.
    ref = parts[-1] if parts else candidate_key
    return ref if ref else candidate_key
