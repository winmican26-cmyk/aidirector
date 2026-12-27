from pathlib import Path
from typing import Any

import cv2

from .config import PipelineConfig
from .io import probe_video_profile


def _normalize_component(component: dict[str, Any] | None, role: str) -> dict[str, Any] | None:
    if not component:
        return None
    output_path = component.get("output_path")
    if not output_path:
        return None
    return {
        **component,
        "role": role,
        "output_path": str(output_path),
    }


def _collect_sequence_components(sequence: dict[str, Any], config: PipelineConfig) -> list[dict[str, Any]]:
    components: list[dict[str, Any]] = []
    setup = _normalize_component(sequence.get("setup_clip"), "setup")
    payoff = _normalize_component(sequence.get("payoff_clip"), "payoff")
    if setup is not None:
        components.append(setup)
    if payoff is not None:
        components.append(payoff)
    if config.sequence_merge_include_reaction:
        for item in sequence.get("reaction_clips") or []:
            normalized = _normalize_component(item, "reaction")
            if normalized is not None:
                components.append(normalized)
    return components


def _component_duration_seconds(component: dict[str, Any]) -> float:
    declared = float(component.get("duration_seconds", 0.0) or 0.0)
    if declared > 0:
        return round(declared, 3)
    try:
        profile = probe_video_profile(component["output_path"])
        return round(float(profile.get("duration_seconds", 0.0) or 0.0), 3)
    except Exception:
        return 0.0


def _pacing_caps(config: PipelineConfig) -> dict[str, float]:
    target_duration = min(
        float(config.max_merged_sequence_duration),
        float(config.target_merged_sequence_duration),
    )
    setup_cap = float(config.max_setup_contribution)
    reaction_cap = float(config.max_reaction_contribution)
    payoff_floor = float(config.min_payoff_contribution)

    if config.pacing_mode == "payoff_heavy":
        setup_cap *= 0.75
        reaction_cap *= 0.7
    elif config.pacing_mode == "reaction_heavy":
        setup_cap *= 0.9
        reaction_cap *= 1.15

    return {
        "target_duration": round(max(0.5, target_duration), 3),
        "setup_cap": round(max(0.0, setup_cap), 3),
        "reaction_cap": round(max(0.0, reaction_cap), 3),
        "payoff_floor": round(max(0.0, payoff_floor), 3),
    }


def _build_trim_plan(sequence: dict[str, Any], config: PipelineConfig) -> dict[str, Any]:
    components = _collect_sequence_components(sequence, config)
    missing_required = []
    for required_role in ("setup", "payoff"):
        required_component = next((item for item in components if item.get("role") == required_role), None)
        if required_component is None or not Path(str(required_component.get("output_path"))).exists():
            missing_required.append(required_role)

    if missing_required and config.sequence_merge_mode == "strict":
        return {
            "components_to_merge": [],
            "suppressed_components": [],
            "original_component_durations": [],
            "trimmed_component_durations": [],
            "replay_like_included": False,
            "replay_like_reason": "missing_required_component_in_strict_mode",
            "blocker": f"missing_sequence_component: {', '.join(missing_required)}",
        }

    caps = _pacing_caps(config)
    target_duration = caps["target_duration"]
    setup_cap = caps["setup_cap"]
    reaction_cap = caps["reaction_cap"]
    payoff_floor = caps["payoff_floor"]

    usable_components: list[dict[str, Any]] = []
    suppressed_components: list[dict[str, Any]] = []
    original_component_durations: list[dict[str, Any]] = []
    trimmed_component_durations: list[dict[str, Any]] = []

    for component in components:
        output_path = Path(str(component.get("output_path")))
        original_duration = _component_duration_seconds(component)
        original_component_durations.append(
            {
                "role": component.get("role"),
                "product_type": component.get("product_type"),
                "output_path": str(output_path),
                "duration_seconds": original_duration,
            }
        )
        if not output_path.exists():
            suppressed_components.append(
                {
                    "role": component.get("role"),
                    "product_type": component.get("product_type"),
                    "output_path": str(output_path),
                    "suppression_reason": "missing_source_clip",
                    "original_duration_seconds": original_duration,
                }
            )
            continue
        if original_duration <= 0:
            suppressed_components.append(
                {
                    "role": component.get("role"),
                    "product_type": component.get("product_type"),
                    "output_path": str(output_path),
                    "suppression_reason": "non_positive_component_duration",
                    "original_duration_seconds": original_duration,
                }
            )
            continue
        usable_components.append({**component, "original_duration_seconds": original_duration})

    included_components: list[dict[str, Any]] = []

    setup_component = next((item for item in usable_components if item.get("role") == "setup"), None)
    if setup_component is not None:
        trimmed = min(setup_component["original_duration_seconds"], setup_cap)
        if trimmed > 0:
            included_components.append(
                {
                    **setup_component,
                    "trimmed_duration_seconds": round(trimmed, 3),
                    "trim_side": "tail",
                    "inclusion_reason": "setup_capped_for_pacing",
                }
            )

    payoff_component = next((item for item in usable_components if item.get("role") == "payoff"), None)
    if payoff_component is not None:
        included_components.append(
            {
                **payoff_component,
                "trimmed_duration_seconds": round(payoff_component["original_duration_seconds"], 3),
                "trim_side": "tail",
                "inclusion_reason": "payoff_protected",
            }
        )

    reaction_components = [item for item in usable_components if item.get("role") == "reaction"]
    reaction_budget_remaining = reaction_cap
    replay_like_included = False
    replay_like_reason = "no_replay_like_component_available"

    for component in reaction_components:
        is_replay_like = str(component.get("product_type") or "") == "replay_like_candidate"
        if is_replay_like and not config.sequence_merge_include_replay_like:
            suppressed_components.append(
                {
                    "role": component.get("role"),
                    "product_type": component.get("product_type"),
                    "output_path": component.get("output_path"),
                    "suppression_reason": "replay_like_disabled_by_config",
                    "original_duration_seconds": component["original_duration_seconds"],
                }
            )
            replay_like_reason = "replay_like_disabled_by_config"
            continue
        if reaction_budget_remaining <= 0:
            suppressed_components.append(
                {
                    "role": component.get("role"),
                    "product_type": component.get("product_type"),
                    "output_path": component.get("output_path"),
                    "suppression_reason": "reaction_budget_exhausted",
                    "original_duration_seconds": component["original_duration_seconds"],
                }
            )
            if is_replay_like:
                replay_like_reason = "reaction_budget_exhausted"
            continue
        trimmed = min(component["original_duration_seconds"], reaction_budget_remaining)
        if is_replay_like and trimmed < float(config.replay_like_inclusion_threshold):
            suppressed_components.append(
                {
                    "role": component.get("role"),
                    "product_type": component.get("product_type"),
                    "output_path": component.get("output_path"),
                    "suppression_reason": "replay_like_below_inclusion_threshold",
                    "original_duration_seconds": component["original_duration_seconds"],
                    "candidate_trimmed_duration_seconds": round(trimmed, 3),
                }
            )
            replay_like_reason = "replay_like_below_inclusion_threshold"
            continue
        included_components.append(
            {
                **component,
                "trimmed_duration_seconds": round(trimmed, 3),
                "trim_side": "head",
                "inclusion_reason": "reaction_retained_with_budget"
                if not is_replay_like
                else "replay_like_retained_with_budget",
            }
        )
        reaction_budget_remaining = round(max(0.0, reaction_budget_remaining - trimmed), 3)
        if is_replay_like:
            replay_like_included = True
            replay_like_reason = "replay_like_retained_with_budget"

    total_duration = sum(float(item.get("trimmed_duration_seconds", 0.0) or 0.0) for item in included_components)
    overflow = round(max(0.0, total_duration - target_duration), 3)

    if overflow > 0:
        setup_entry = next((item for item in included_components if item.get("role") == "setup"), None)
        if setup_entry is not None:
            reducible = float(setup_entry["trimmed_duration_seconds"])
            reduction = min(reducible, overflow)
            setup_entry["trimmed_duration_seconds"] = round(reducible - reduction, 3)
            overflow = round(max(0.0, overflow - reduction), 3)

        reaction_entries = [item for item in included_components if item.get("role") == "reaction"]
        for reaction_entry in reversed(reaction_entries):
            if overflow <= 0:
                break
            reducible = float(reaction_entry["trimmed_duration_seconds"])
            reduction = min(reducible, overflow)
            reaction_entry["trimmed_duration_seconds"] = round(reducible - reduction, 3)
            overflow = round(max(0.0, overflow - reduction), 3)

        payoff_entry = next((item for item in included_components if item.get("role") == "payoff"), None)
        if payoff_entry is not None and overflow > 0:
            reducible = max(0.0, float(payoff_entry["trimmed_duration_seconds"]) - payoff_floor)
            reduction = min(reducible, overflow)
            payoff_entry["trimmed_duration_seconds"] = round(float(payoff_entry["trimmed_duration_seconds"]) - reduction, 3)
            overflow = round(max(0.0, overflow - reduction), 3)

    final_components: list[dict[str, Any]] = []
    for item in included_components:
        trimmed_duration = round(float(item.get("trimmed_duration_seconds", 0.0) or 0.0), 3)
        if trimmed_duration <= 0:
            suppressed_components.append(
                {
                    "role": item.get("role"),
                    "product_type": item.get("product_type"),
                    "output_path": item.get("output_path"),
                    "suppression_reason": "trimmed_to_zero_by_pacing",
                    "original_duration_seconds": item.get("original_duration_seconds"),
                }
            )
            if str(item.get("product_type") or "") == "replay_like_candidate":
                replay_like_included = False
                replay_like_reason = "replay_like_trimmed_to_zero_by_pacing"
            continue

        trim_side = str(item.get("trim_side") or "tail")
        original_duration = float(item.get("original_duration_seconds", 0.0) or 0.0)
        trim_start = 0.0 if trim_side == "head" else max(0.0, original_duration - trimmed_duration)
        trim_end = trim_start + trimmed_duration
        planned = {
            **item,
            "original_duration_seconds": round(original_duration, 3),
            "trimmed_duration_seconds": trimmed_duration,
            "trim_start_offset_seconds": round(trim_start, 3),
            "trim_end_offset_seconds": round(trim_end, 3),
        }
        final_components.append(planned)
        trimmed_component_durations.append(
            {
                "role": planned.get("role"),
                "product_type": planned.get("product_type"),
                "output_path": planned.get("output_path"),
                "duration_seconds": trimmed_duration,
            }
        )

    blocker = None
    if not final_components:
        blocker = "no_sequence_components_available_for_merge"
    elif overflow > 0:
        blocker = "merged_sequence_target_duration_unreachable_without_overtrimming_payoff"

    return {
        "components_to_merge": final_components,
        "suppressed_components": suppressed_components,
        "original_component_durations": original_component_durations,
        "trimmed_component_durations": trimmed_component_durations,
        "replay_like_included": replay_like_included,
        "replay_like_reason": replay_like_reason,
        "blocker": blocker,
    }


def _write_merged_video(components_to_merge: list[dict[str, Any]], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    writer = None
    try:
        for component in components_to_merge:
            cap = cv2.VideoCapture(str(component["output_path"]))
            if not cap.isOpened():
                raise RuntimeError(f"unable_to_open_component: {component['output_path']}")

            fps = cap.get(cv2.CAP_PROP_FPS) or 12.0
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            if width <= 0 or height <= 0:
                cap.release()
                raise RuntimeError(f"invalid_component_dimensions: {component['output_path']}")

            if writer is None:
                writer = cv2.VideoWriter(
                    str(output_path),
                    cv2.VideoWriter_fourcc(*"mp4v"),
                    fps,
                    (width, height),
                )

            start_frame = max(0, int(round(float(component.get("trim_start_offset_seconds", 0.0) or 0.0) * fps)))
            frame_count = max(1, int(round(float(component.get("trimmed_duration_seconds", 0.0) or 0.0) * fps)))

            cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
            frames_written = 0
            while frames_written < frame_count:
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                writer.write(frame)
                frames_written += 1
            cap.release()
        if writer is None:
            raise RuntimeError("no_component_frames_written")
    finally:
        if writer is not None:
            writer.release()


def merge_event_sequence(
    *,
    sequence: dict[str, Any],
    output_path: str | Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    trim_plan = _build_trim_plan(sequence, config)
    blocker = trim_plan.get("blocker")
    components_to_merge = list(trim_plan.get("components_to_merge", []))

    if blocker and config.sequence_merge_mode == "strict":
        return {
            "merged_output_path": None,
            "merged_duration_seconds": None,
            "components_used": components_to_merge,
            "suppressed_components": trim_plan.get("suppressed_components", []),
            "original_component_durations": trim_plan.get("original_component_durations", []),
            "trimmed_component_durations": trim_plan.get("trimmed_component_durations", []),
            "pacing_mode_used": config.pacing_mode,
            "replay_like_included": trim_plan.get("replay_like_included", False),
            "replay_like_reason": trim_plan.get("replay_like_reason"),
            "video_profile": None,
            "blocker": blocker,
        }

    if not components_to_merge:
        return {
            "merged_output_path": None,
            "merged_duration_seconds": None,
            "components_used": [],
            "suppressed_components": trim_plan.get("suppressed_components", []),
            "original_component_durations": trim_plan.get("original_component_durations", []),
            "trimmed_component_durations": trim_plan.get("trimmed_component_durations", []),
            "pacing_mode_used": config.pacing_mode,
            "replay_like_included": trim_plan.get("replay_like_included", False),
            "replay_like_reason": trim_plan.get("replay_like_reason"),
            "video_profile": None,
            "blocker": blocker or "no_sequence_components_available_for_merge",
        }

    try:
        _write_merged_video(components_to_merge, output_path)
        profile = probe_video_profile(output_path)
        return {
            "merged_output_path": str(output_path),
            "merged_duration_seconds": profile.get("duration_seconds"),
            "components_used": components_to_merge,
            "suppressed_components": trim_plan.get("suppressed_components", []),
            "original_component_durations": trim_plan.get("original_component_durations", []),
            "trimmed_component_durations": trim_plan.get("trimmed_component_durations", []),
            "pacing_mode_used": config.pacing_mode,
            "replay_like_included": trim_plan.get("replay_like_included", False),
            "replay_like_reason": trim_plan.get("replay_like_reason"),
            "video_profile": profile,
            "blocker": blocker,
        }
    except Exception as exc:
        return {
            "merged_output_path": None,
            "merged_duration_seconds": None,
            "components_used": components_to_merge,
            "suppressed_components": trim_plan.get("suppressed_components", []),
            "original_component_durations": trim_plan.get("original_component_durations", []),
            "trimmed_component_durations": trim_plan.get("trimmed_component_durations", []),
            "pacing_mode_used": config.pacing_mode,
            "replay_like_included": trim_plan.get("replay_like_included", False),
            "replay_like_reason": trim_plan.get("replay_like_reason"),
            "video_profile": None,
            "blocker": f"sequence_merge_failed: {exc}",
        }
