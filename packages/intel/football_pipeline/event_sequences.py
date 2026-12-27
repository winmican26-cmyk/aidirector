from __future__ import annotations

from typing import Any


def _component_sort_key(item: dict[str, Any]) -> tuple[Any, ...]:
    return (
        float(item.get("start_time", 0.0) or 0.0),
        str(item.get("product_type") or item.get("event_type") or ""),
        str(item.get("trust_class") or ""),
    )


def _normalize_component(
    *,
    role: str,
    payload: dict[str, Any] | None,
    default_trust_class: str,
    review_decision: str | None = None,
) -> dict[str, Any] | None:
    if not payload:
        return None
    return {
        "role": role,
        "product_type": payload.get("product_type"),
        "event_type": payload.get("event_type"),
        "start_time": payload.get("start_time"),
        "end_time": payload.get("end_time"),
        "duration_seconds": payload.get("duration_seconds"),
        "output_path": payload.get("captioned_output_path") or payload.get("final_output_path") or payload.get("exported_path") or payload.get("packaged_output_path"),
        "trust_class": payload.get("trust_class", default_trust_class),
        "review_decision": payload.get("review_decision", review_decision),
        "output_group": payload.get("output_group"),
        "metadata_path": payload.get("metadata_path"),
        "blocker": payload.get("blocker"),
    }


def assemble_event_sequence(
    *,
    asset: str,
    event_index: int,
    downstream_event_used: dict[str, Any],
    setup_clip: dict[str, Any] | None,
    payoff_clip: dict[str, Any] | None,
    reaction_clips: list[dict[str, Any]],
    review_decision: str | None,
) -> dict[str, Any]:
    normalized_setup = _normalize_component(
        role="setup",
        payload=setup_clip,
        default_trust_class="build_up_candidate",
        review_decision=review_decision,
    )
    normalized_payoff = _normalize_component(
        role="payoff",
        payload=payoff_clip,
        default_trust_class="trusted_baseline",
        review_decision=review_decision,
    )
    normalized_reactions = [
        component
        for component in (
            _normalize_component(
                role="reaction",
                payload=item,
                default_trust_class=item.get("trust_class", "trusted_baseline"),
                review_decision=review_decision,
            )
            for item in reaction_clips
        )
        if component
    ]
    normalized_reactions.sort(key=_component_sort_key)

    blockers = []
    if not normalized_payoff:
        blockers.append("missing_payoff_clip_for_event_sequence")
    sequence_components = [item for item in [normalized_setup, normalized_payoff, *normalized_reactions] if item]
    return {
        "asset": asset,
        "event_index": int(event_index),
        "downstream_event_used": downstream_event_used,
        "setup_clip": normalized_setup,
        "payoff_clip": normalized_payoff,
        "reaction_clips": normalized_reactions,
        "components_in_order": sequence_components,
        "review_decision": review_decision,
        "blockers": blockers,
    }


def build_event_sequence_summary(
    *,
    assets_tested: list[str],
    sequences: list[dict[str, Any]],
    config_used: dict[str, Any],
    relationship_to_main_summaries: dict[str, Any],
) -> dict[str, Any]:
    ordered = sorted(
        sequences,
        key=lambda item: (
            str(item.get("asset") or ""),
            float(((item.get("payoff_clip") or {}).get("start_time", 0.0)) or 0.0),
            int(item.get("event_index", 0) or 0),
        ),
    )
    return {
        "assets_tested": assets_tested,
        "event_sequences": ordered,
        "config_used": config_used,
        "relationship_to_main_summaries": relationship_to_main_summaries,
    }
