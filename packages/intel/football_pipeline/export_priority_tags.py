from __future__ import annotations

from typing import Any

from .config import PipelineConfig


SUPPORTED_PRIORITY_TAGS = {
    "top_pick",
    "strongest_payoff",
    "safest_trusted",
    "review_upside",
    "sequence_story_pick",
}


def _allowed_tags(config: PipelineConfig) -> set[str]:
    return set(config.allowed_priority_tags or SUPPORTED_PRIORITY_TAGS)


def assign_export_priority_tags(
    selected_exports: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    allowed = _allowed_tags(config)
    ranked = sorted(
        selected_exports,
        key=lambda item: (
            int(item.get("ranking_order", 0) or 0),
            str(item.get("asset") or ""),
            int(item.get("sequence_index", 0) or 0),
        ),
    )

    tagged: list[dict[str, Any]] = []
    for item in ranked:
        trust_classes = set(item.get("trust_class_summary") or [])
        review_decision = str(item.get("review_decision_summary") or "")
        event_type = str((item.get("downstream_event_used") or {}).get("downstream_event_type") or "")
        score = float(item.get("final_sequence_score", 0.0) or 0.0)
        tags: list[str] = []
        rationale: list[str] = []

        if int(item.get("ranking_order", 0) or 0) == 1 and "top_pick" in allowed:
            tags.append("top_pick")
            rationale.append(f"top_pick because it is the highest-ranked selected export at score {score:.4f}.")

        if event_type == "goal_event" and "strongest_payoff" in allowed:
            tags.append("strongest_payoff")
            rationale.append("strongest_payoff because the downstream event is a goal-side payoff sequence.")

        if config.trust_class_affects_export_priority_tags and "trusted_baseline" in trust_classes and "safest_trusted" in allowed:
            tags.append("safest_trusted")
            rationale.append("safest_trusted because the selected short includes trusted_baseline output.")

        if (
            config.review_promoted_outputs_may_receive_upside_tags
            and "review_promoted" in trust_classes
            and "review_upside" in allowed
        ):
            tags.append("review_upside")
            rationale.append("review_upside because the selected short is review-promoted and kept as an upside pick rather than a safest-trusted pick.")

        if (
            item.get("sequence_index") is not None
            and item.get("ranking_order") is not None
            and item.get("downstream_event_used")
            and "sequence_story_pick" in allowed
            and item.get("selection_reason")
        ):
            has_setup_signal = "build_up_candidate" in trust_classes or "build_up" in str(item.get("selection_reason") or "")
            if has_setup_signal:
                tags.append("sequence_story_pick")
                rationale.append("sequence_story_pick because the export keeps a setup-to-payoff sequence shape instead of an isolated payoff only.")

        if not tags:
            rationale.append("No priority tag assigned because the current export signals did not meet an allowed tagging rule.")

        deduped_tags: list[str] = []
        for tag in tags:
            if tag not in deduped_tags:
                deduped_tags.append(tag)

        tagged.append(
            {
                **item,
                "export_priority_tags": deduped_tags,
                "export_priority_rationale": rationale,
            }
        )
    return tagged
