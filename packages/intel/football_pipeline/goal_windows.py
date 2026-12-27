from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from .config import PipelineConfig


@dataclass
class GoalCandidateWindow:
    change_index: int
    variant_rank: int
    window_type: str
    start_time: float
    end_time: float
    source_previous_score: str
    source_new_score: str
    detected_at: float
    confirmed_at: float
    rationale: str
    confidence_bucket: Optional[str] = None
    transition_type: Optional[str] = None
    notes: list[str] = field(default_factory=list)


def _get_change_value(change: Any, field_name: str, default: Any = None) -> Any:
    if isinstance(change, dict):
        return change.get(field_name, default)
    return getattr(change, field_name, default)


def clamp_window(start_time: float, end_time: float, video_duration: float) -> tuple[float, float]:
    duration = max(0.0, float(video_duration))
    start = max(0.0, min(float(start_time), duration))
    end = max(0.0, min(float(end_time), duration))
    if end < start:
        end = start
    return round(start, 3), round(end, 3)


def _build_variant_specs(config: PipelineConfig) -> list[tuple[str, str]]:
    specs = [
        (
            "pre_change_attack",
            "Anchors the attacking phase before the scoreboard update so manual review can catch buildup and strike context.",
        ),
        (
            "tight_goal_window",
            "Keeps the likely goal moment just before the scorebug changes, with only a short aftermath because exact strike timing is still unknown.",
        ),
        (
            "post_change_reaction",
            "Starts near the confirmed scoreboard transition and extends after it to capture celebration, reaction, or immediate replay tail.",
        ),
    ]
    return specs[: max(1, config.goal_candidate_variants_per_change)]


def generate_goal_candidate_windows(
    confirmed_score_changes: Iterable[Any],
    *,
    video_duration: float,
    config: PipelineConfig,
) -> list[GoalCandidateWindow]:
    windows: list[GoalCandidateWindow] = []
    pre = float(config.goal_candidate_pre_window_seconds)
    post = float(config.goal_candidate_post_window_seconds)
    tight = float(config.goal_candidate_tight_window_seconds)

    for change_index, change in enumerate(confirmed_score_changes):
        detected_at = float(_get_change_value(change, "detected_at", 0.0) or 0.0)
        confirmed_at = float(_get_change_value(change, "confirmed_at", detected_at) or detected_at)
        previous_score = str(_get_change_value(change, "previous_score", "unknown"))
        new_score = str(_get_change_value(change, "new_score", "unknown"))
        confidence_bucket = _get_change_value(change, "confidence_bucket")
        transition_type = _get_change_value(change, "transition_type")
        change_notes = list(_get_change_value(change, "notes", []) or [])

        window_shapes = {
            "pre_change_attack": (detected_at - pre, confirmed_at + min(3.0, post * 0.25)),
            "tight_goal_window": (detected_at - tight, confirmed_at + min(4.0, max(1.0, tight * 0.5))),
            "post_change_reaction": (max(0.0, detected_at - min(2.0, tight * 0.25)), confirmed_at + post),
        }

        for variant_rank, (window_type, rationale) in enumerate(_build_variant_specs(config), start=1):
            start_time, end_time = clamp_window(
                window_shapes[window_type][0],
                window_shapes[window_type][1],
                video_duration,
            )
            windows.append(
                GoalCandidateWindow(
                    change_index=change_index,
                    variant_rank=variant_rank,
                    window_type=window_type,
                    start_time=start_time,
                    end_time=end_time,
                    source_previous_score=previous_score,
                    source_new_score=new_score,
                    detected_at=round(detected_at, 3),
                    confirmed_at=round(confirmed_at, 3),
                    rationale=rationale,
                    confidence_bucket=confidence_bucket,
                    transition_type=transition_type,
                    notes=change_notes,
                )
            )

    return windows


def build_goal_candidate_report(
    *,
    video_path: str,
    backend_name: str,
    roi: list[int] | tuple[int, int, int, int] | None,
    segmentation_template: Optional[str],
    confirmed_score_changes: Iterable[Any],
    candidate_windows: Iterable[GoalCandidateWindow],
    config: PipelineConfig,
    blocker: Optional[str] = None,
) -> dict[str, Any]:
    serialized_changes = []
    for change in confirmed_score_changes:
        anchor_start = _get_change_value(change, "anchor_search_window_start")
        anchor_end = _get_change_value(change, "anchor_search_window_end")
        if anchor_start is None or anchor_end is None:
            anchor_window = _get_change_value(change, "anchor_search_window")
            if isinstance(anchor_window, (list, tuple)) and len(anchor_window) == 2:
                anchor_start, anchor_end = anchor_window
        serialized_changes.append(
            {
                "previous_score": _get_change_value(change, "previous_score"),
                "new_score": _get_change_value(change, "new_score"),
                "previous_start_time": _get_change_value(change, "previous_start_time"),
                "previous_end_time": _get_change_value(change, "previous_end_time"),
                "new_start_time": _get_change_value(change, "new_start_time"),
                "new_end_time": _get_change_value(change, "new_end_time"),
                "detected_at": _get_change_value(change, "detected_at"),
                "confirmed_at": _get_change_value(change, "confirmed_at"),
                "confidence_score": _get_change_value(change, "confidence_score"),
                "confidence_bucket": _get_change_value(change, "confidence_bucket"),
                "transition_type": _get_change_value(change, "transition_type"),
                "anchor_search_window_start": anchor_start,
                "anchor_search_window_end": anchor_end,
                "notes": list(_get_change_value(change, "notes", []) or []),
            }
        )

    serialized_windows = [
        {
            "change_index": window.change_index,
            "variant_rank": window.variant_rank,
            "window_type": window.window_type,
            "start_time": window.start_time,
            "end_time": window.end_time,
            "source_previous_score": window.source_previous_score,
            "source_new_score": window.source_new_score,
            "detected_at": window.detected_at,
            "confirmed_at": window.confirmed_at,
            "confidence_bucket": window.confidence_bucket,
            "transition_type": window.transition_type,
            "rationale": window.rationale,
            "notes": window.notes,
        }
        for window in candidate_windows
    ]

    effective_blocker = blocker
    if not effective_blocker and not serialized_windows:
        effective_blocker = "No confirmed score changes were available, so no score-change-based goal candidate windows could be emitted."

    return {
        "file_used": video_path,
        "backend_used": backend_name,
        "roi_used": list(roi) if roi is not None else None,
        "segmentation_template_used": segmentation_template,
        "confirmed_score_changes_used": serialized_changes,
        "candidate_windows_generated": serialized_windows,
        "config_used": {
            "goal_candidate_pre_window_seconds": config.goal_candidate_pre_window_seconds,
            "goal_candidate_post_window_seconds": config.goal_candidate_post_window_seconds,
            "goal_candidate_tight_window_seconds": config.goal_candidate_tight_window_seconds,
            "goal_candidate_variants_per_change": config.goal_candidate_variants_per_change,
        },
        "summary": {
            "confirmed_score_change_count": len(serialized_changes),
            "candidate_window_count": len(serialized_windows),
        },
        "blocker": effective_blocker,
    }


def build_reaction_clip_product(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    reaction_candidate: dict[str, Any],
    exported_path: Optional[str] = None,
    metadata_path: Optional[str] = None,
    blocker: Optional[str] = None,
) -> dict[str, Any]:
    start_time = round(float(reaction_candidate.get("start_time", 0.0)), 3)
    end_time = round(float(reaction_candidate.get("end_time", start_time)), 3)
    duration = round(max(0.0, end_time - start_time), 3)
    rationale = reaction_candidate.get("ranking_explanation") or reaction_candidate.get("rationale")
    return {
        "product_type": "reaction_clip",
        "file_used": video_path,
        "change_index": int(reaction_candidate.get("change_index", 0) or 0),
        "window_type": reaction_candidate.get("window_type"),
        "start_time": start_time,
        "end_time": end_time,
        "duration_seconds": duration,
        "source_previous_score": reaction_candidate.get("source_previous_score"),
        "source_new_score": reaction_candidate.get("source_new_score"),
        "confirmed_score_change_used": confirmed_score_change,
        "rank_score": reaction_candidate.get("rank_score"),
        "rationale": rationale,
        "exported_path": exported_path,
        "metadata_path": metadata_path,
        "blocker": blocker,
    }
