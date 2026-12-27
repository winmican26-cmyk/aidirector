from __future__ import annotations

from collections import Counter
from typing import Any

from .config import PipelineConfig


def _candidate_key(item: dict[str, Any]) -> tuple[str, int, int]:
    return (
        str(item.get("asset") or ""),
        int(item.get("sequence_index", 0) or 0),
        int(item.get("ranking_order", 0) or 0),
    )


def _event_family(item: dict[str, Any]) -> str:
    downstream = item.get("downstream_event_used") or {}
    event_type = str(downstream.get("downstream_event_type") or "")
    candidate_source = str(item.get("candidate_source") or "event_sequence")
    if candidate_source == "dribble_sequence" or event_type == "dribble_sequence_candidate":
        return "dribble_sequence"
    if event_type == "goal_event":
        return "goal_sequence"
    return "non_goal_sequence"


def _is_review_promoted(item: dict[str, Any]) -> bool:
    return "review_promoted" in set(item.get("trust_class_summary") or [])


def _is_trusted_baseline(item: dict[str, Any]) -> bool:
    return "trusted_baseline" in set(item.get("trust_class_summary") or [])


def _decorate(item: dict[str, Any]) -> dict[str, Any]:
    return {
        **item,
        "event_family": _event_family(item),
        "candidate_source": item.get("candidate_source", "event_sequence"),
    }


def apply_export_diversity_policy(
    ranked_candidates: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    decorated = [_decorate(item) for item in ranked_candidates]
    target_count = min(int(config.max_final_exports), len(decorated))
    if not config.enable_final_export_diversity_policy:
        selected = [
            {
                **item,
                "diversity_policy_applied": "rank_only_selection",
                "diversity_reason": "selected_by_rank_without_diversity_policy",
            }
            for item in decorated[:target_count]
        ]
        excluded = [
            {
                **item,
                "diversity_policy_applied": "rank_only_exclusion",
                "diversity_reason": "outside_top_n_final_export_limit",
            }
            for item in decorated[target_count:]
        ]
        return {
            "selected_candidates": selected,
            "excluded_candidates": excluded,
            "diversity_policy_applied": False,
            "policy_mode": "rank_only_selection",
        }

    source_cap = int(config.max_exports_per_candidate_source) if config.max_exports_per_candidate_source is not None else 10**9
    max_review = int(config.max_review_promoted_exports) if config.max_review_promoted_exports is not None else 10**9
    min_trusted = int(config.minimum_trusted_baseline_exports)

    selected: list[dict[str, Any]] = []
    selected_keys: set[tuple[str, int, int]] = set()
    source_counts: Counter[str] = Counter()
    review_count = 0
    trusted_count = 0
    skip_reasons: dict[tuple[str, int, int], str] = {}

    def _select(item: dict[str, Any], *, policy: str, reason: str) -> None:
        nonlocal review_count, trusted_count
        key = _candidate_key(item)
        if key in selected_keys:
            return
        selected_keys.add(key)
        source_counts[item["event_family"]] += 1
        if _is_review_promoted(item):
            review_count += 1
        if _is_trusted_baseline(item):
            trusted_count += 1
        selected.append(
            {
                **item,
                "diversity_policy_applied": policy,
                "diversity_reason": reason,
            }
        )

    def _can_select(item: dict[str, Any]) -> tuple[bool, str | None]:
        if source_counts[item["event_family"]] >= source_cap:
            return False, "candidate_source_diversity_cap_reached"
        if _is_review_promoted(item) and review_count >= max_review:
            return False, "max_review_promoted_exports_reached"
        return True, None

    if min_trusted > 0:
        for item in decorated:
            if len(selected) >= target_count or trusted_count >= min_trusted:
                break
            if not _is_trusted_baseline(item):
                continue
            allowed, reason = _can_select(item)
            if allowed:
                _select(
                    item,
                    policy="minimum_trusted_baseline_reservation",
                    reason="selected_to_satisfy_minimum_trusted_baseline_exports",
                )
            elif reason:
                skip_reasons[_candidate_key(item)] = reason

    for item in decorated:
        if len(selected) >= target_count:
            break
        key = _candidate_key(item)
        if key in selected_keys:
            continue
        allowed, reason = _can_select(item)
        if allowed:
            _select(
                item,
                policy="rank_plus_diversity_policy",
                reason="selected_by_rank_with_diversity_constraints",
            )
        elif reason:
            skip_reasons[key] = reason

    if len(selected) < target_count and config.diversity_selection_mode == "greedy_with_backfill":
        for item in decorated:
            if len(selected) >= target_count:
                break
            key = _candidate_key(item)
            if key in selected_keys or key not in skip_reasons:
                continue
            _select(
                item,
                policy="diversity_backfill_after_pool_exhaustion",
                reason=f"selected_after_relaxing_{skip_reasons[key]}",
            )

    excluded: list[dict[str, Any]] = []
    for item in decorated:
        key = _candidate_key(item)
        if key in selected_keys:
            continue
        excluded.append(
            {
                **item,
                "diversity_policy_applied": "diversity_policy_exclusion",
                "diversity_reason": skip_reasons.get(key, "outside_top_n_final_export_limit"),
            }
        )

    selected.sort(
        key=lambda item: (
            int(item.get("ranking_order", 0) or 0),
            str(item.get("asset") or ""),
            int(item.get("sequence_index", 0) or 0),
        )
    )
    excluded.sort(
        key=lambda item: (
            int(item.get("ranking_order", 0) or 0),
            str(item.get("asset") or ""),
            int(item.get("sequence_index", 0) or 0),
        )
    )
    return {
        "selected_candidates": selected,
        "excluded_candidates": excluded,
        "diversity_policy_applied": True,
        "policy_mode": config.diversity_selection_mode,
    }
