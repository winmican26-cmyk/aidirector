from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import cv2

from .config import PipelineConfig


def assemble_candidate_reels(
    candidate_export_packages: list[dict[str, Any]],
    *,
    job_dir: Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Assemble one merged candidate reel per exported candidate package.

    Takes candidate export packages and assembles a single playable reel
    for each candidate by concatenating the selected clips in a
    deterministic order.

    This does NOT produce polished editorial output. It produces a
    functional merged reel from the available clip metadata.
    """
    if not config.candidate_reel_assembly_enabled:
        return {
            "candidate_reels": [],
            "blockers": [{"reason": "candidate_reel_assembly_disabled"}],
        }

    if not candidate_export_packages:
        return {
            "candidate_reels": [],
            "blockers": [{"reason": "no_export_packages_available"}],
        }

    order_mode = str(config.candidate_reel_order_mode or "overall_then_category")
    max_duration = float(config.max_candidate_reel_duration or 0.0)
    include_overall = bool(config.include_overall_clips_in_candidate_reel)
    include_dribble = bool(config.include_dribble_clips_in_candidate_reel)
    include_build_up = bool(config.include_build_up_clips_in_candidate_reel)
    merge_mode = str(config.candidate_reel_merge_mode or "concat")

    reels: list[dict[str, Any]] = []

    for pkg in candidate_export_packages:
        rep_key = str(pkg.get("representative_candidate_key") or "")
        rep_label = str(pkg.get("representative_candidate_label") or rep_key)
        rank = pkg.get("rank")
        export_folder = str(pkg.get("export_folder") or "")

        if not rep_key:
            continue

        # Build ordered clip list.
        ordered_clips, component_order = _build_ordered_clip_list(
            pkg,
            order_mode=order_mode,
            include_overall=include_overall,
            include_dribble=include_dribble,
            include_build_up=include_build_up,
        )

        if not ordered_clips:
            reels.append({
                "representative_candidate_key": rep_key,
                "representative_candidate_label": rep_label,
                "rank": rank,
                "reel_output_path": None,
                "reel_component_order": [],
                "included_categories": [],
                "total_reel_duration": 0.0,
                "rationale": f"No clips available for candidate '{rep_label}' ({rep_key}). Cannot assemble reel.",
                "blocker": "no_clips_available_for_reel",
            })
            continue

        # Determine output path.
        export_dir = Path(export_folder) if export_folder else job_dir
        reel_name = f"reel_{rep_key}"
        reel_output_path = export_dir / f"{reel_name}.mp4"

        # Assemble the reel.
        reel_result = _assemble_reel(
            ordered_clips,
            output_path=reel_output_path,
            merge_mode=merge_mode,
            max_duration=max_duration,
        )

        included_categories = sorted({
            str(c.get("export_category") or "") for c in ordered_clips
        })

        reels.append({
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "rank": rank,
            "reel_output_path": str(reel_result.get("output_path", reel_output_path)),
            "reel_component_order": component_order,
            "included_categories": included_categories,
            "total_reel_duration": reel_result.get("total_duration", 0.0),
            "rationale": _build_reel_rationale(
                rep_key=rep_key,
                rep_label=rep_label,
                rank=rank,
                clip_count=len(component_order),
                included_categories=included_categories,
                total_duration=reel_result.get("total_duration", 0.0),
            ),
            "blocker": reel_result.get("blocker"),
        })

    return {
        "candidate_reels": reels,
        "blockers": [
            {"representative_candidate_key": r.get("representative_candidate_key"), "reason": r.get("blocker")}
            for r in reels if r.get("blocker")
        ],
    }


def _build_ordered_clip_list(
    pkg: dict[str, Any],
    *,
    order_mode: str,
    include_overall: bool,
    include_dribble: bool,
    include_build_up: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build an ordered list of clips for reel assembly.

    Returns (clips, component_order).
    """
    all_clips: list[dict[str, Any]] = []

    if include_overall:
        all_clips.extend(pkg.get("exported_overall_clips", []))
    if include_dribble:
        all_clips.extend(pkg.get("exported_dribble_clips", []))
    if include_build_up:
        all_clips.extend(pkg.get("exported_build_up_clips", []))

    # De-duplicate by (asset, event_type, event_index).
    seen: set[tuple[str, str, int]] = set()
    unique: list[dict[str, Any]] = []
    for clip in all_clips:
        clip_key = (
            str(clip.get("asset") or ""),
            str(clip.get("event_type") or ""),
            int(clip.get("event_index", 0) or 0),
        )
        if clip_key not in seen:
            seen.add(clip_key)
            unique.append(clip)

    # Sort deterministically.
    if order_mode == "category_then_confidence":
        # Group by category: overall first, then dribble, then build_up.
        category_order = {"overall": 0, "dribble": 1, "build_up": 2}
        unique.sort(
            key=lambda c: (
                category_order.get(str(c.get("export_category") or ""), 99),
                -float((c.get("clip_confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0),
                int(c.get("event_index", 0) or 0),
            ),
        )
    elif order_mode == "confidence_then_category":
        unique.sort(
            key=lambda c: (
                -float((c.get("clip_confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0),
                {"overall": 0, "dribble": 1, "build_up": 2}.get(str(c.get("export_category") or ""), 99),
                int(c.get("event_index", 0) or 0),
            ),
        )
    else:
        # Default: overall_then_category — overall first, then dribble, then build_up.
        category_order = {"overall": 0, "dribble": 1, "build_up": 2}
        unique.sort(
            key=lambda c: (
                category_order.get(str(c.get("export_category") or ""), 99),
                int(c.get("event_index", 0) or 0),
            ),
        )

    # Build component order metadata.
    component_order = [
        {
            "clip_index": idx + 1,
            "asset": c.get("asset"),
            "event_type": c.get("event_type"),
            "export_category": c.get("export_category"),
            "source_output_path": c.get("source_output_path"),
        }
        for idx, c in enumerate(unique)
    ]

    return unique, component_order


def _assemble_reel(
    clips: list[dict[str, Any]],
    *,
    output_path: Path,
    merge_mode: str,
    max_duration: float,
) -> dict[str, Any]:
    """Assemble a reel from a list of clips.

    Uses cv2 to read and concatenate clips into a single output file.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Collect all source paths.
    source_paths: list[str] = []
    for clip in clips:
        path = str(clip.get("source_output_path") or "")
        if path:
            source_paths.append(path)

    if not source_paths:
        return {
            "output_path": str(output_path),
            "total_duration": 0.0,
            "blocker": "no_source_paths_available",
        }

    total_duration = 0.0
    clips_to_use: list[str] = []

    for path in source_paths:
        if max_duration > 0 and total_duration >= max_duration:
            break
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            cap.release()
            continue
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = frame_count / fps
        cap.release()

        if max_duration > 0 and total_duration + duration > max_duration:
            # Clip would exceed max duration — skip it.
            continue

        clips_to_use.append(path)
        total_duration += duration

    if not clips_to_use:
        return {
            "output_path": str(output_path),
            "total_duration": 0.0,
            "blocker": "no_readable_source_clips",
        }

    # Concatenate using ffmpeg.
    _concat_clips_ffmpeg(clips_to_use, output_path)

    # Measure final duration.
    if output_path.exists():
        cap = cv2.VideoCapture(str(output_path))
        if cap.isOpened():
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            total_duration = frame_count / fps
            cap.release()

    return {
        "output_path": str(output_path),
        "total_duration": round(total_duration, 3),
        "blocker": None,
    }


def _concat_clips_ffmpeg(clips: list[str], output_path: Path) -> None:
    """Concatenate clips using ffmpeg concat demuxer."""
    import tempfile

    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for clip in clips:
            # Use forward slashes for ffmpeg concat file format.
            safe_path = clip.replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{safe_path}'\n")
        concat_file = f.name

    try:
        result = subprocess.run(
            [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                "-i", concat_file,
                "-c", "copy",
                str(output_path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
        )
        if result.returncode != 0:
            raise subprocess.CalledProcessError(result.returncode, "ffmpeg")
    except (subprocess.TimeoutExpired, FileNotFoundError, subprocess.CalledProcessError):
        # Fallback: use cv2 to create a simple combined video.
        _concat_clips_cv2(clips, output_path)
    finally:
        Path(concat_file).unlink(missing_ok=True)


def _concat_clips_cv2(clips: list[str], output_path: Path) -> None:
    """Fallback: concatenate clips using cv2 (re-encode)."""
    target_width = 360
    target_height = 640
    target_fps = 30.0

    writer = cv2.VideoWriter(
        str(output_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        target_fps,
        (target_width, target_height),
    )

    for clip_path in clips:
        cap = cv2.VideoCapture(clip_path)
        if not cap.isOpened():
            continue
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            # Resize to target.
            frame = cv2.resize(frame, (target_width, target_height))
            writer.write(frame)
        cap.release()

    writer.release()


def _build_reel_rationale(
    *,
    rep_key: str,
    rep_label: str,
    rank: int | None,
    clip_count: int,
    included_categories: list[str],
    total_duration: float,
) -> str:
    """Build a human-readable rationale for the candidate reel."""
    rank_str = f"Rank {rank}" if rank is not None else "Unranked"
    cats = ", ".join(included_categories) if included_categories else "none"
    return (
        f"Assembled reel for '{rep_label}' ({rep_key}) at {rank_str} "
        f"with {clip_count} clip(s) from categories [{cats}] "
        f"and total duration {total_duration:.1f}s."
    )
