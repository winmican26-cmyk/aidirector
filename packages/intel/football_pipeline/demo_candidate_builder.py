"""
Demo-specific candidate builder for OmegaClips demo mode.

Creates non-uniform, score-biased fallback candidates that don't look
like evenly sliced video.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Optional


@dataclass
class DemoCandidate:
    start_sec: float
    end_sec: float
    peak_sec: float
    source: str
    score: float
    event_type_label: str


DEMO_EVENT_TYPE_BOOSTS = {
    "likely_goal_moment": 0.30,
    "likely_save_like_aftermath": 0.22,
    "likely_dribble_breakthrough": 0.20,
    "likely_scramble_box_action": 0.18,
    "likely_cutback_or_final_pass": 0.17,
    "likely_cross_like_delivery": 0.14,
    "key_moment_fallback": 0.08,
}

QUERY_EVENT_TYPE_MAP = {
    "goal": ["likely_goal_moment"],
    "goals": ["likely_goal_moment"],
    "save": ["likely_save_like_aftermath"],
    "saves": ["likely_save_like_aftermath"],
    "dribble": ["likely_dribble_breakthrough"],
    "dribbles": ["likely_dribble_breakthrough"],
    "cross": ["likely_cross_like_delivery"],
    "crosses": ["likely_cross_like_delivery"],
    "big chance": ["likely_goal_moment", "likely_scramble_box_action", "likely_cutback_or_final_pass"],
    "big chances": ["likely_goal_moment", "likely_scramble_box_action", "likely_cutback_or_final_pass"],
}


def build_non_uniform_fallback_candidates(
    video_duration_sec: float,
    target_count: int,
    clip_len_sec: float = 12.0,
    seed: int = 42,
) -> list[DemoCandidate]:
    """
    Build non-uniform fallback clips for demo mode.
    
    Avoids evenly spaced segmentation by using jittered anchor points with
    mild center-of-match and late-match bias.
    """
    if video_duration_sec <= clip_len_sec:
        return [
            DemoCandidate(
                start_sec=0.0,
                end_sec=video_duration_sec,
                peak_sec=video_duration_sec / 2,
                source="demo_fallback",
                score=0.2,
                event_type_label="key_moment_fallback",
            )
        ]

    rng = random.Random(seed)
    usable_end = max(video_duration_sec - clip_len_sec, 0.0)

    anchors: list[float] = []
    for i in range(target_count * 3):
        base = usable_end * (i + 1) / (target_count * 3 + 1)

        weight = 1.0 + 0.35 * math.sin((base / max(video_duration_sec, 1.0)) * math.pi)
        late_bias = 0.15 if base > video_duration_sec * 0.55 else 0.0
        jitter = rng.uniform(-18.0, 18.0)

        proposed = max(0.0, min(usable_end, base * weight + jitter + late_bias * base))
        anchors.append(proposed)

    anchors = sorted(anchors)

    selected: list[float] = []
    min_gap = max(clip_len_sec * 0.75, 8.0)
    for a in anchors:
        if not selected or all(abs(a - prev) >= min_gap for prev in selected):
            selected.append(a)
        if len(selected) >= target_count:
            break

    results: list[DemoCandidate] = []
    labels = [
        "likely_goal_moment",
        "likely_save_like_aftermath",
        "likely_dribble_breakthrough",
        "likely_cutback_or_final_pass",
        "likely_scramble_box_action",
        "likely_cross_like_delivery",
        "key_moment_fallback",
    ]

    for idx, start in enumerate(selected):
        end = min(video_duration_sec, start + clip_len_sec)
        peak = start + (end - start) * 0.55
        results.append(
            DemoCandidate(
                start_sec=round(start, 2),
                end_sec=round(end, 2),
                peak_sec=round(peak, 2),
                source="demo_fallback",
                score=round(0.2 + (0.03 * (idx % 5)), 3),
                event_type_label=labels[idx % len(labels)],
            )
        )

    return results


def compute_demo_value(event: dict) -> float:
    """Compute demo value score for event ranking."""
    base = float(event.get("confidence", 0.0))
    packaging = float(event.get("packaging_quality_score", 0.0))
    event_type = event.get("event_type_label", "key_moment_fallback")
    event_boost = DEMO_EVENT_TYPE_BOOSTS.get(event_type, 0.05)

    return round((0.45 * base) + (0.35 * packaging) + event_boost, 4)


def diversify_and_select(events: list[dict], target_count: int) -> list[dict]:
    """Select diverse events avoiding clustering and same-type spam."""
    selected = []
    type_counts: dict[str, int] = {}

    for ev in events:
        label = ev.get("event_type_label", "unknown")
        if type_counts.get(label, 0) >= 3:
            continue

        if selected:
            too_close = any(
                abs(ev.get("peak_sec", 0) - s.get("peak_sec", 0)) < 20
                for s in selected
            )
            if too_close:
                continue

        selected.append(ev)
        type_counts[label] = type_counts.get(label, 0) + 1

        if len(selected) >= target_count:
            break

    return selected


def apply_query_intent_boost(result: dict, parsed_query: dict) -> float:
    """Apply query intent boost to result score."""
    base = float(result.get("score", 0.0))
    requested = (parsed_query.get("event_type") or "").lower()
    event_type = result.get("event_type_label", "")

    boosted_types = QUERY_EVENT_TYPE_MAP.get(requested, [])
    if event_type in boosted_types:
        base += 0.25

    expanded = parsed_query.get("expanded_terms", [])
    if any(term in requested for term in expanded):
        base += 0.05

    return round(base, 4)


def rank_events_for_demo(
    events: list[dict],
    target_count: int = 12,
    query: Optional[dict] = None,
) -> list[dict]:
    """Rank events for demo with query alignment and diversity."""
    if not events:
        return []

    scored = []
    for ev in events:
        score = compute_demo_value(ev)
        if query:
            score = apply_query_intent_boost(ev, query)
        scored.append((score, ev))

    scored.sort(key=lambda x: x[0], reverse=True)
    ranked = [ev for _, ev in scored]

    return diversify_and_select(ranked, target_count)