from __future__ import annotations

from typing import Any


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _rounded(value: Any, digits: int = 3) -> float | None:
    parsed = _as_float(value)
    if parsed is None:
        return None
    return round(parsed, digits)


def _compact_signal_summary(
    *,
    label: str,
    score: Any,
    rationale: Any,
    start_time: Any = None,
    end_time: Any = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    summary = {
        "label": label,
        "score": _rounded(score),
        "summary": str(rationale or "no_summary_available"),
        "start_time": _rounded(start_time, 2),
        "end_time": _rounded(end_time, 2),
    }
    if extra:
        summary.update({key: value for key, value in extra.items() if value is not None})
    return summary


def _score_change_summary(confirmed_score_change: dict[str, Any] | None) -> dict[str, Any]:
    payload = confirmed_score_change or {}
    return {
        "previous_score": payload.get("previous_score"),
        "new_score": payload.get("new_score"),
        "confidence_score": _rounded(payload.get("confidence_score")),
        "transition_type": payload.get("transition_type"),
        "detected_at": _rounded(payload.get("detected_at"), 2),
        "confirmed_at": _rounded(payload.get("confirmed_at"), 2),
        "summary": (
            f"{payload.get('previous_score')} -> {payload.get('new_score')} "
            f"({payload.get('transition_type') or 'unknown'} transition)"
            if payload.get("previous_score") or payload.get("new_score")
            else "no_score_change_summary_available"
        ),
        "notes": list(payload.get("notes", []))[:3],
    }


def _action_summary(clip_products: dict[str, Any] | None) -> dict[str, Any]:
    payload = (clip_products or {}).get("localized_action_clip") or {}
    return _compact_signal_summary(
        label="action",
        score=payload.get("final_score"),
        rationale=payload.get("rationale"),
        start_time=payload.get("start_time"),
        end_time=payload.get("end_time"),
        extra={
            "duration_seconds": _rounded(payload.get("duration_seconds"), 2),
            "product_type": payload.get("product_type"),
        },
    )


def _reaction_summary(reaction_refinement: dict[str, Any] | None) -> dict[str, Any]:
    payload = (reaction_refinement or {}).get("celebration_clip_selected") or {}
    return _compact_signal_summary(
        label="reaction",
        score=payload.get("final_score"),
        rationale=payload.get("rationale"),
        start_time=payload.get("start_time"),
        end_time=payload.get("end_time"),
        extra={
            "duration_seconds": _rounded(payload.get("duration_seconds"), 2),
            "product_type": payload.get("product_type"),
        },
    )


def _replay_summary(replay_clustering: dict[str, Any] | None) -> dict[str, Any]:
    payload = (replay_clustering or {}).get("replay_like_candidate") or {}
    return _compact_signal_summary(
        label="replay_like",
        score=payload.get("replay_like_score"),
        rationale=payload.get("why_it_scored") or payload.get("why_it_was_chosen"),
        start_time=payload.get("start_time"),
        end_time=payload.get("end_time"),
        extra={
            "duration_seconds": _rounded(payload.get("window_duration_seconds"), 2),
            "replay_rank": payload.get("replay_rank"),
        },
    )


def _blocker_list(blockers: dict[str, Any] | None) -> list[str]:
    values: list[str] = []
    for key, value in (blockers or {}).items():
        if not value:
            continue
        values.append(f"{key}: {value}")
    return values


def build_event_evidence_card(
    *,
    asset: str,
    event_index: int,
    event_confidence: dict[str, Any] | None,
    confirmed_score_change: dict[str, Any] | None,
    clip_products: dict[str, Any] | None,
    reaction_refinement: dict[str, Any] | None,
    replay_clustering: dict[str, Any] | None,
    blockers: dict[str, Any] | None,
    render_status: str,
    review_decision: str | None,
    trust_class: str,
    verbosity_mode: str = "compact",
) -> dict[str, Any]:
    confidence = event_confidence or {}
    card = {
        "asset": asset,
        "event_index": int(event_index),
        "confidence_score": _rounded(confidence.get("raw_confidence_score"), 4),
        "confidence_tier": confidence.get("confidence_tier"),
        "score_change_evidence_summary": _score_change_summary(confirmed_score_change),
        "action_evidence_summary": _action_summary(clip_products),
        "reaction_evidence_summary": _reaction_summary(reaction_refinement),
        "replay_like_evidence_summary": _replay_summary(replay_clustering),
        "blockers": _blocker_list(blockers),
        "render_status": render_status,
        "review_decision": review_decision,
        "trust_class": trust_class,
    }
    if verbosity_mode == "verbose":
        card["confidence_rationale"] = confidence.get("confidence_rationale")
        card["component_breakdown"] = confidence.get("component_breakdown")
    return card


def with_evidence_card_overrides(
    card: dict[str, Any] | None,
    *,
    render_status: str | None = None,
    review_decision: str | None = None,
    trust_class: str | None = None,
) -> dict[str, Any] | None:
    if not isinstance(card, dict):
        return None
    updated = dict(card)
    if render_status is not None:
        updated["render_status"] = render_status
    if review_decision is not None:
        updated["review_decision"] = review_decision
    if trust_class is not None:
        updated["trust_class"] = trust_class
    return updated
