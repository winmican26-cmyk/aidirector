from __future__ import annotations

from typing import Any, Optional

import cv2

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .confidence_tiering import score_weighted_signal_confidence
from .evidence_cards import build_event_evidence_card
from .io import probe_video
from .window_ranking import compute_audio_peak_score, compute_shot_change_density


def _candidate_window_size(config: PipelineConfig) -> float:
    return max(6.0, float(config.goal_candidate_tight_window_seconds))


def generate_non_goal_candidate_windows(
    *,
    duration_sec: float,
    config: PipelineConfig,
) -> list[dict[str, float]]:
    size = _candidate_window_size(config)
    step = max(2.0, round(float(config.non_goal_duplicate_suppression_gap) / 2.0, 2))
    windows = []
    idx = 0
    current = 0.0
    last_start = max(0.0, duration_sec - size)
    while current <= last_start + 1e-9:
        start_time = round(current, 3)
        end_time = round(min(duration_sec, current + size), 3)
        windows.append(
            {
                "event_index": idx,
                "start_time": start_time,
                "end_time": end_time,
                "duration_seconds": round(end_time - start_time, 3),
            }
        )
        idx += 1
        current += step
    return windows


def _score_change_in_aftermath(
    *,
    confirmed_score_changes: list[dict[str, Any]],
    start_time: float,
    end_time: float,
    aftermath_window: float,
) -> dict[str, Any]:
    aftermath_end = end_time + aftermath_window
    overlapping = []
    for change in confirmed_score_changes:
        detected_at = float(change.get("detected_at", change.get("confirmed_at", 0.0)) or 0.0)
        confirmed_at = float(change.get("confirmed_at", detected_at) or detected_at)
        if start_time <= confirmed_at <= aftermath_end or start_time <= detected_at <= aftermath_end:
            overlapping.append(
                {
                    "previous_score": change.get("previous_score"),
                    "new_score": change.get("new_score"),
                    "detected_at": round(detected_at, 3),
                    "confirmed_at": round(confirmed_at, 3),
                }
            )
    return {
        "aftermath_window_end": round(aftermath_end, 3),
        "confirmed_score_changes_in_window": overlapping,
        "no_score_change_confirmed": len(overlapping) == 0,
    }


def _distance_to_nearest_score_change(
    *,
    confirmed_score_changes: list[dict[str, Any]],
    center_time: float,
) -> float | None:
    distances = []
    for change in confirmed_score_changes:
        for key in ("detected_at", "confirmed_at"):
            value = change.get(key)
            if value is None:
                continue
            distances.append(abs(center_time - float(value)))
    if not distances:
        return None
    return min(distances)


def _compute_motion_intensity(
    video_path: str,
    *,
    window_start: float,
    window_end: float,
    config: PipelineConfig,
) -> dict[str, float]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {"motion_spike_score": 0.0, "motion_intensity": 0.0}

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    timestamps = []
    current = window_start
    step = max(0.5, float(config.window_ranking_frame_sample_step))
    while current <= window_end + 1e-9:
        timestamps.append(round(current, 3))
        current += step

    frames = []
    for ts in timestamps:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(ts * fps)))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA)
        frames.append(small)
    cap.release()

    if len(frames) < 2:
        return {"motion_spike_score": 0.0, "motion_intensity": 0.0}

    deltas = []
    for idx in range(1, len(frames)):
        delta = cv2.absdiff(frames[idx], frames[idx - 1])
        deltas.append(float(delta.mean()))

    mean_motion = sum(deltas) / len(deltas)
    threshold = max(0.001, float(config.non_goal_motion_spike_threshold))
    return {
        "motion_spike_score": round(min(1.0, mean_motion / threshold), 3),
        "motion_intensity": round(mean_motion, 3),
    }


def _compute_replay_like_support(
    video_path: str,
    *,
    event_end: float,
    duration_sec: float,
    config: PipelineConfig,
    visual_signal_overrides: Optional[dict[tuple[float, float], dict[str, Any]]] = None,
) -> dict[str, float]:
    support_window_start = round(min(duration_sec, event_end + 2.0), 3)
    support_window_end = round(min(duration_sec, support_window_start + 6.0), 3)
    if support_window_end <= support_window_start:
        return {
            "replay_like_support_score": 0.0,
            "replay_support_window_start": support_window_start,
            "replay_support_window_end": support_window_end,
        }
    override = (visual_signal_overrides or {}).get((support_window_start, support_window_end))
    if override and "shot_change_score" in override:
        shot_change_score = float(override.get("shot_change_score", 0.0))
    else:
        shot_change_score = float(
            compute_shot_change_density(
                video_path,
                window_start=support_window_start,
                window_end=support_window_end,
                cfg=config,
            ).get("score", 0.0)
        )
    return {
        "replay_like_support_score": round(min(1.0, shot_change_score), 3),
        "replay_support_window_start": support_window_start,
        "replay_support_window_end": support_window_end,
    }


def _audio_persistence_score(
    audio_signals: list[Any],
    *,
    start_time: float,
    end_time: float,
    config: PipelineConfig,
) -> dict[str, float]:
    hits = []
    for signal in audio_signals:
        t = float(getattr(signal, "t", -1.0))
        zscore = float(getattr(signal, "zscore", 0.0))
        if start_time <= t <= end_time and zscore > 0:
            hits.append(zscore)
    if not hits:
        return {"audio_persistence_score": 0.0, "audio_signal_count": 0.0}
    normalized = [min(1.0, score / max(0.001, float(config.audio_peak_z))) for score in hits]
    score = min(1.0, (sum(normalized) / len(normalized)) * min(1.0, len(hits) / 3.0))
    return {
        "audio_persistence_score": round(score, 4),
        "audio_signal_count": float(len(hits)),
    }


def _window_position_features(
    *,
    start_time: float,
    end_time: float,
    duration_sec: float,
) -> dict[str, float]:
    if duration_sec <= 0:
        return {"late_window_score": 0.0, "early_window_score": 0.0}
    center = (start_time + end_time) / 2.0
    normalized = max(0.0, min(1.0, center / duration_sec))
    return {
        "late_window_score": round(normalized, 4),
        "early_window_score": round(1.0 - normalized, 4),
    }


def _reaction_shape_score(
    *,
    replay_like_support_score: float,
    audio_persistence_score: float,
    audio_peak_score: float,
) -> float:
    value = (
        (0.5 * replay_like_support_score)
        + (0.3 * audio_persistence_score)
        + (0.2 * max(0.0, audio_persistence_score - (audio_peak_score * 0.6)))
    )
    return round(max(0.0, min(1.0, value)), 4)


def _mid_replay_support_score(replay_like_support_score: float) -> float:
    distance = abs(replay_like_support_score - 0.5)
    return round(max(0.0, 1.0 - (distance / 0.5)), 4)


def _blocked_shot_interruption_score(
    *,
    shot_change_score: float,
    reaction_shape_score: float,
    replay_like_support_score: float,
    audio_persistence_score: float,
) -> float:
    mid_replay = _mid_replay_support_score(replay_like_support_score)
    value = (
        (0.35 * shot_change_score)
        + (0.25 * reaction_shape_score)
        + (0.20 * mid_replay)
        + (0.20 * audio_persistence_score)
    )
    return round(max(0.0, min(1.0, value)), 4)


def _weighted_label_score(components: dict[str, float], weights: dict[str, float]) -> float:
    denom = sum(abs(value) for value in weights.values()) or 1.0
    total = sum(weights[key] * float(components.get(key, 0.0)) for key in weights)
    return round(max(0.0, min(1.0, total / denom)), 4)


def _classify_non_goal_candidate(
    *,
    audio_peak_score: float,
    audio_persistence_score: float,
    motion_score: float,
    shot_change_score: float,
    replay_like_support_score: float,
    late_window_score: float,
    early_window_score: float,
    reaction_shape_score: float,
    config: PipelineConfig,
) -> dict[str, Any]:
    save_components = {
        "replay_like_support": replay_like_support_score,
        "reaction_shape": reaction_shape_score,
        "audio_persistence": audio_persistence_score,
        "late_window": late_window_score,
        "shot_change": shot_change_score,
    }
    near_miss_components = {
        "shot_change": shot_change_score,
        "audio_peak": audio_peak_score,
        "motion": motion_score,
        "early_window": early_window_score,
        "low_replay_penalty": max(0.0, 1.0 - replay_like_support_score),
    }
    blocked_shot_components = {
        "shot_change": shot_change_score,
        "interruption_profile": _blocked_shot_interruption_score(
            shot_change_score=shot_change_score,
            reaction_shape_score=reaction_shape_score,
            replay_like_support_score=replay_like_support_score,
            audio_persistence_score=audio_persistence_score,
        ),
        "reaction_shape": reaction_shape_score,
        "audio_persistence": audio_persistence_score,
        "mid_replay_support": _mid_replay_support_score(replay_like_support_score),
    }
    save_score = _weighted_label_score(
        save_components,
        {
            "replay_like_support": config.save_candidate_replay_support_weight,
            "reaction_shape": config.save_candidate_reaction_shape_weight,
            "audio_persistence": config.save_candidate_audio_persistence_weight,
            "late_window": config.save_candidate_late_window_weight,
            "shot_change": config.save_candidate_shot_change_weight,
        },
    )
    near_miss_score = _weighted_label_score(
        near_miss_components,
        {
            "shot_change": config.near_miss_candidate_shot_change_weight,
            "audio_peak": config.near_miss_candidate_audio_peak_weight,
            "motion": config.near_miss_candidate_motion_weight,
            "early_window": config.near_miss_candidate_early_window_weight,
            "low_replay_penalty": config.near_miss_candidate_low_replay_penalty_weight,
        },
    )
    blocked_shot_score = _weighted_label_score(
        blocked_shot_components,
        {
            "shot_change": config.blocked_shot_candidate_shot_change_weight,
            "interruption_profile": config.blocked_shot_candidate_interruption_profile_weight,
            "reaction_shape": config.blocked_shot_candidate_reaction_shape_weight,
            "audio_persistence": config.blocked_shot_candidate_audio_persistence_weight,
            "mid_replay_support": config.blocked_shot_candidate_mid_replay_weight,
        },
    )
    class_scores = {
        "save_candidate": save_score,
        "near_miss_candidate": near_miss_score,
        "blocked_shot_candidate": blocked_shot_score,
    }
    ranked_scores = sorted(class_scores.items(), key=lambda item: (-item[1], item[0]))
    selected_label, selected_score = ranked_scores[0]
    second_label, second_score = ranked_scores[1]
    margin = round(abs(selected_score - second_score), 4)
    ambiguous = margin < float(config.non_goal_label_ambiguity_threshold)

    if ambiguous:
        if config.non_goal_ambiguous_label_behavior == "prefer_save":
            selected_label = "save_candidate"
        elif config.non_goal_ambiguous_label_behavior == "prefer_near_miss":
            selected_label = "near_miss_candidate"
        elif config.non_goal_ambiguous_label_behavior == "prefer_blocked_shot":
            selected_label = "blocked_shot_candidate"

    if selected_label == "save_candidate":
        rationale = (
            f"Assigned save_candidate because replay-like support {replay_like_support_score:.3f}, "
            f"reaction shape {reaction_shape_score:.3f}, and audio persistence {audio_persistence_score:.3f} "
            f"outweighed {second_label} by margin {margin:.3f}."
        )
    elif selected_label == "near_miss_candidate":
        rationale = (
            f"Assigned near_miss_candidate because shot-change {shot_change_score:.3f}, "
            f"audio peak {audio_peak_score:.3f}, and low-replay tendency {near_miss_components['low_replay_penalty']:.3f} "
            f"outweighed {second_label} by margin {margin:.3f}."
        )
    else:
        rationale = (
            f"Assigned blocked_shot_candidate because interruption profile {blocked_shot_components['interruption_profile']:.3f}, "
            f"shot-change {shot_change_score:.3f}, and mid-range replay support {blocked_shot_components['mid_replay_support']:.3f} "
            f"outweighed {second_label} by margin {margin:.3f}."
        )

    blocker = None
    if margin < float(config.non_goal_label_min_margin):
        blocker = "non_goal_label_margin_is_weak"
    elif ambiguous:
        blocker = "non_goal_label_is_ambiguous"

    return {
        "selected_label": selected_label,
        "label_rationale": rationale,
        "label_scores": {
            "save_candidate_score": save_score,
            "near_miss_candidate_score": near_miss_score,
            "blocked_shot_candidate_score": blocked_shot_score,
        },
        "label_components": {
            "save_candidate": save_components,
            "near_miss_candidate": near_miss_components,
            "blocked_shot_candidate": blocked_shot_components,
        },
        "label_margin": margin,
        "label_ambiguous": ambiguous,
        "ambiguity_state": "ambiguous" if ambiguous else "clear",
        "label_runner_up": second_label,
        "blocker": blocker,
    }


def _suppress_duplicates(
    candidates: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for candidate in candidates:
        center = float(candidate.get("center_time", 0.0))
        if any(abs(center - float(existing.get("center_time", 0.0))) < float(config.non_goal_duplicate_suppression_gap) for existing in kept):
            continue
        kept.append(candidate)
        if len(kept) >= int(config.max_non_goal_events_to_return):
            break
    return kept


def detect_non_goal_events(
    *,
    video_path: str,
    asset_path: str,
    confirmed_score_changes: list[dict[str, Any]],
    config: PipelineConfig,
    duration_sec: float | None = None,
    audio_signals: Optional[list[Any]] = None,
    visual_signal_overrides: Optional[dict[tuple[float, float], dict[str, Any]]] = None,
) -> dict[str, Any]:
    if not config.enable_non_goal_event_detection:
        return {
            "asset_used": asset_path,
            "candidate_events_found": [],
            "blockers": ["non_goal_event_detection_disabled"],
            "config_used": {
                "enable_non_goal_event_detection": config.enable_non_goal_event_detection,
            },
        }

    duration_sec = float(duration_sec if duration_sec is not None else probe_video(video_path)[0])
    blockers: list[str] = []
    if audio_signals is None:
        try:
            audio_signals = AudioAnalyzer(config.audio_window_sec).analyze(video_path, step_sec=config.audio_step_sec)
        except Exception:
            audio_signals = []
            blockers.append("audio_analysis_failed_for_non_goal_detection")
    candidate_windows = generate_non_goal_candidate_windows(duration_sec=duration_sec, config=config)
    evaluated: list[dict[str, Any]] = []

    for window in candidate_windows:
        start_time = float(window["start_time"])
        end_time = float(window["end_time"])
        center_time = round((start_time + end_time) / 2.0, 3)
        nearest_score_change = _distance_to_nearest_score_change(
            confirmed_score_changes=confirmed_score_changes,
            center_time=center_time,
        )
        if nearest_score_change is not None and nearest_score_change < float(config.non_goal_aftermath_no_score_change_window):
            continue

        override = (visual_signal_overrides or {}).get((start_time, end_time), {})
        audio_peak_score, audio_peak_zscore = compute_audio_peak_score(audio_signals, start_time, end_time, config)
        shot_change = compute_shot_change_density(video_path, window_start=start_time, window_end=end_time, cfg=config)
        motion = _compute_motion_intensity(video_path, window_start=start_time, window_end=end_time, config=config)
        if override:
            audio_peak_score = float(override.get("audio_peak_score", audio_peak_score))
            audio_peak_zscore = float(override.get("audio_peak_zscore", audio_peak_zscore))
            shot_change = {
                **shot_change,
                **{key: value for key, value in override.items() if key.startswith("shot_change_")},
            }
            motion = {
                **motion,
                **{key: value for key, value in override.items() if key.startswith("motion_")},
            }

        aftermath = _score_change_in_aftermath(
            confirmed_score_changes=confirmed_score_changes,
            start_time=start_time,
            end_time=end_time,
            aftermath_window=float(config.non_goal_aftermath_no_score_change_window),
        )
        if not aftermath["no_score_change_confirmed"]:
            continue

        replay_support = _compute_replay_like_support(
            video_path,
            event_end=end_time,
            duration_sec=duration_sec,
            config=config,
            visual_signal_overrides=visual_signal_overrides,
        )
        if override:
            replay_support["replay_like_support_score"] = float(
                override.get("replay_like_support_score", replay_support["replay_like_support_score"])
            )

        shot_change_score = float(shot_change.get("score", 0.0))
        motion_score = float(motion.get("motion_spike_score", 0.0))
        if audio_peak_score < float(config.non_goal_audio_spike_threshold):
            continue
        if max(motion_score, shot_change_score) < float(config.non_goal_shot_change_threshold):
            continue

        components = {
            "audio": round(audio_peak_score, 4),
            "motion": round(motion_score, 4),
            "shot_change": round(shot_change_score, 4),
            "replay_like_support": round(float(replay_support.get("replay_like_support_score", 0.0)), 4),
            "scoreboard_non_change_confirmation": 1.0,
        }
        confidence = score_weighted_signal_confidence(
            components=components,
            weights={
                "audio": config.non_goal_audio_weight,
                "motion": config.non_goal_motion_weight,
                "shot_change": config.non_goal_shot_change_weight,
                "replay_like_support": config.non_goal_replay_like_support_weight,
                "scoreboard_non_change_confirmation": config.non_goal_scoreboard_non_change_weight,
            },
            config=config,
            rationale_order=["audio", "motion", "shot_change", "replay_like_support", "scoreboard_non_change_confirmation"],
        )
        raw_score = float(confidence["raw_confidence_score"])
        if raw_score < float(config.non_goal_candidate_min_score):
            continue

        persistence = _audio_persistence_score(
            audio_signals,
            start_time=start_time,
            end_time=end_time,
            config=config,
        )
        timing_features = _window_position_features(
            start_time=start_time,
            end_time=end_time,
            duration_sec=duration_sec,
        )
        reaction_shape_score = _reaction_shape_score(
            replay_like_support_score=float(replay_support.get("replay_like_support_score", 0.0)),
            audio_persistence_score=float(persistence.get("audio_persistence_score", 0.0)),
            audio_peak_score=audio_peak_score,
        )
        label_result = _classify_non_goal_candidate(
            audio_peak_score=audio_peak_score,
            audio_persistence_score=float(persistence.get("audio_persistence_score", 0.0)),
            motion_score=motion_score,
            shot_change_score=shot_change_score,
            replay_like_support_score=float(replay_support.get("replay_like_support_score", 0.0)),
            late_window_score=float(timing_features.get("late_window_score", 0.0)),
            early_window_score=float(timing_features.get("early_window_score", 0.0)),
            reaction_shape_score=reaction_shape_score,
            config=config,
        )
        event_type = str(label_result["selected_label"])
        classification_rationale = str(label_result["label_rationale"])
        blocker = label_result.get("blocker")

        event_evidence_card = build_event_evidence_card(
            asset=asset_path,
            event_index=int(window["event_index"]),
            event_confidence=confidence,
            confirmed_score_change=None,
            clip_products={
                "localized_action_clip": {
                    "product_type": event_type,
                    "start_time": start_time,
                    "end_time": end_time,
                    "duration_seconds": window["duration_seconds"],
                    "final_score": shot_change_score,
                    "rationale": classification_rationale,
                }
            },
            reaction_refinement={
                "celebration_clip_selected": {
                    "product_type": event_type,
                    "start_time": start_time,
                    "end_time": end_time,
                    "duration_seconds": window["duration_seconds"],
                    "final_score": max(audio_peak_score, motion_score),
                    "rationale": f"non-goal reaction profile leaned on audio peak {audio_peak_zscore:.3f} and motion intensity {motion.get('motion_intensity', 0.0):.3f}",
                }
            },
            replay_clustering={
                "replay_like_candidate": {
                    "start_time": replay_support.get("replay_support_window_start"),
                    "end_time": replay_support.get("replay_support_window_end"),
                    "window_duration_seconds": round(
                        float(replay_support.get("replay_support_window_end", 0.0))
                        - float(replay_support.get("replay_support_window_start", 0.0)),
                        3,
                    ),
                    "replay_like_score": replay_support.get("replay_like_support_score"),
                    "why_it_scored": classification_rationale,
                    "replay_rank": 1,
                }
            },
            blockers={"classification": blocker} if blocker else {},
            render_status="non_goal_candidate",
            review_decision=None,
            trust_class="non_goal_candidate",
            verbosity_mode=config.evidence_card_verbosity_mode,
        )

        evaluated.append(
            {
                "asset": asset_path,
                "event_index": int(window["event_index"]),
                "event_type": event_type,
                "start_time": start_time,
                "end_time": end_time,
                "center_time": center_time,
                "raw_score": round(raw_score, 4),
                "evidence_breakdown": {
                "audio_peak_score": round(audio_peak_score, 4),
                "audio_peak_zscore": round(audio_peak_zscore, 4),
                "audio_persistence_score": round(float(persistence.get("audio_persistence_score", 0.0)), 4),
                "audio_signal_count": round(float(persistence.get("audio_signal_count", 0.0)), 4),
                "motion_spike_score": round(motion_score, 4),
                "motion_intensity": round(float(motion.get("motion_intensity", 0.0)), 4),
                "shot_change_score": round(shot_change_score, 4),
                "shot_change_density": round(float(shot_change.get("density", 0.0)), 4),
                "replay_like_support_score": round(float(replay_support.get("replay_like_support_score", 0.0)), 4),
                "reaction_shape_score": round(reaction_shape_score, 4),
                "late_window_score": round(float(timing_features.get("late_window_score", 0.0)), 4),
                "early_window_score": round(float(timing_features.get("early_window_score", 0.0)), 4),
            },
            "assigned_label": event_type,
            "label_rationale": classification_rationale,
            "label_scores": label_result.get("label_scores"),
            "label_components": label_result.get("label_components"),
            "label_margin": label_result.get("label_margin"),
            "label_ambiguous": label_result.get("label_ambiguous"),
            "ambiguity_state": label_result.get("ambiguity_state"),
            "why_candidate_is_save_candidate_vs_near_miss_candidate": classification_rationale,
            "scoreboard_non_change_evidence": aftermath,
            "raw_confidence_score": confidence["raw_confidence_score"],
            "confidence_tier": confidence["confidence_tier"],
            "confidence_rationale": confidence["confidence_rationale"],
                "ambiguity_policy_applied": "awaiting_non_goal_render_policy",
                "final_status": "candidate_detected",
                "final_status_reason": "awaiting_non_goal_ranking_policy",
                "render_review_recommendation": (
                    "review_priority"
                    if confidence["confidence_tier"] in {config.confidence_tier_high_label, config.confidence_tier_medium_label}
                    else "review_candidate"
                    if confidence["confidence_tier"] == config.confidence_tier_review_label
                    else "weak_candidate_hold"
                ),
                "blocker": blocker,
                "event_evidence_card": event_evidence_card,
            }
        )

    evaluated.sort(
        key=lambda item: (
            -float(item["raw_score"]),
            0 if item["event_type"] == "save_candidate" else 1,
            float(item["start_time"]),
        )
    )
    deduped = _suppress_duplicates(evaluated, config=config)
    for idx, item in enumerate(deduped):
        item["event_index"] = idx
        if isinstance(item.get("event_evidence_card"), dict):
            item["event_evidence_card"]["event_index"] = idx

    return {
        "asset_used": asset_path,
        "candidate_events_found": deduped,
        "candidate_event_count": len(deduped),
            "config_used": {
                "enable_non_goal_event_detection": config.enable_non_goal_event_detection,
                "non_goal_audio_spike_threshold": config.non_goal_audio_spike_threshold,
                "non_goal_motion_spike_threshold": config.non_goal_motion_spike_threshold,
                "non_goal_shot_change_threshold": config.non_goal_shot_change_threshold,
                "non_goal_aftermath_no_score_change_window": config.non_goal_aftermath_no_score_change_window,
                "non_goal_candidate_min_score": config.non_goal_candidate_min_score,
                "max_non_goal_events_to_return": config.max_non_goal_events_to_return,
                "non_goal_duplicate_suppression_gap": config.non_goal_duplicate_suppression_gap,
                "save_candidate_replay_support_weight": config.save_candidate_replay_support_weight,
                "save_candidate_reaction_shape_weight": config.save_candidate_reaction_shape_weight,
                "save_candidate_audio_persistence_weight": config.save_candidate_audio_persistence_weight,
                "save_candidate_late_window_weight": config.save_candidate_late_window_weight,
                "save_candidate_shot_change_weight": config.save_candidate_shot_change_weight,
                "near_miss_candidate_shot_change_weight": config.near_miss_candidate_shot_change_weight,
                "near_miss_candidate_audio_peak_weight": config.near_miss_candidate_audio_peak_weight,
                "near_miss_candidate_motion_weight": config.near_miss_candidate_motion_weight,
                "near_miss_candidate_early_window_weight": config.near_miss_candidate_early_window_weight,
                "near_miss_candidate_low_replay_penalty_weight": config.near_miss_candidate_low_replay_penalty_weight,
                "blocked_shot_candidate_shot_change_weight": config.blocked_shot_candidate_shot_change_weight,
                "blocked_shot_candidate_interruption_profile_weight": config.blocked_shot_candidate_interruption_profile_weight,
                "blocked_shot_candidate_reaction_shape_weight": config.blocked_shot_candidate_reaction_shape_weight,
                "blocked_shot_candidate_audio_persistence_weight": config.blocked_shot_candidate_audio_persistence_weight,
                "blocked_shot_candidate_mid_replay_weight": config.blocked_shot_candidate_mid_replay_weight,
                "non_goal_label_ambiguity_threshold": config.non_goal_label_ambiguity_threshold,
                "non_goal_label_min_margin": config.non_goal_label_min_margin,
                "non_goal_ambiguous_label_behavior": config.non_goal_ambiguous_label_behavior,
                "non_goal_ambiguity_render_penalty": config.non_goal_ambiguity_render_penalty,
                "non_goal_ambiguity_review_threshold": config.non_goal_ambiguity_review_threshold,
                "non_goal_render_ambiguous_events": config.non_goal_render_ambiguous_events,
                "non_goal_ambiguous_events_default_to_review": config.non_goal_ambiguous_events_default_to_review,
            },
            "blockers": blockers if deduped else blockers + ["no_non_goal_candidates_found"],
        }
