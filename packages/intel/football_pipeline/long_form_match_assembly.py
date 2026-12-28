"""
Long-Form Match Assembly — RG-9 (11–13 minute match highlights)

Produces a single 660–780 second video that captures:
  • Every detected goal
  • Every assist / dangerous cutback / through-ball
  • Every shot on / off target
  • Every major dribble breakthrough
  • Every notable save
  • Other high-importance events

The output is assembled directly from the source video so the original crowd
atmosphere audio is preserved (copyright-safe — no licensed music overlay).

Pipeline:
  1. build_match_clip_catalog()  — rank all events by importance
  2. plan_long_form_segments()   — target 660-780 s, cover all key event types
  3. render_long_form_assembly() — concat + transcode via ffmpeg
"""
from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .config import PipelineConfig
from .audio_processing import probe_source_audio
from .io import probe_video_profile, ensure_dir

logger = logging.getLogger("omegaclips.long_form")

# Priority order — lower index = higher priority
_EVENT_PRIORITY: dict[str, int] = {
    "likely_goal_moment":              0,
    "goal":                            0,
    "likely_penalty_kick":             1,
    "likely_cutback_or_final_pass":    1,
    "likely_shot_like_action":         2,
    "likely_dribble_breakthrough":     3,
    "likely_save_like_aftermath":      3,
    "likely_keeper_punch_or_claim":    4,
    "likely_red_card_moment":          4,
    "likely_cross_like_delivery":      5,
    "likely_tackle_action":            5,
    "likely_foul_or_hard_tackle":      5,
    "likely_aerial_contest":           6,
    "likely_yellow_card_moment":       6,
    "likely_scramble_box_action":      6,
    "likely_corner_kick_restart":      7,
    "likely_free_kick_restart":        7,
    "likely_clearance_or_reset_touch": 8,
    "likely_throw_in_restart":         9,
    "likely_goal_kick_restart":        9,
    "unresolved_or_ambiguous_action":  10,
}

# Minimum clip importance threshold for long-form inclusion
_MIN_IMPORTANCE_SCORE = 0.45

# Context padding applied to each clip in the long-form video (seconds)
_DEFAULT_CONTEXT_PRE  = 4.0   # seconds before the event peak
_DEFAULT_CONTEXT_POST = 3.0   # seconds after the event peak


# ── Public entry point ────────────────────────────────────────────────────────

def assemble_long_form_match(
    *,
    source_video_path: str | Path,
    packaged_events: list[dict[str, Any]],
    render_exec_result: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
    output_dir: str | Path | None = None,
    job_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Assemble an 11–13 minute match-highlights video from all detected events.

    Parameters
    ----------
    source_video_path : path to the original full match video
    packaged_events   : list of events produced by the FI stack
    render_exec_result: RG-4 output (used to find already-rendered short clips)
    config            : PipelineConfig
    output_dir        : where to write the long-form MP4
    job_dir           : job workspace directory

    Returns
    -------
    dict with keys: output_path, duration_sec, segment_count, blockers, warnings
    """
    if config is None:
        config = PipelineConfig()

    if not getattr(config, "long_form_enabled", True):
        return _disabled_result()

    source_path = Path(source_video_path)
    if not source_path.exists():
        return _error_result(f"source_video_not_found: {source_path}")

    # Determine output directory
    if output_dir is None:
        out_dir = source_path.parent / getattr(config, "long_form_output_dir_pattern", "long_form")
    else:
        out_dir = Path(output_dir)
    ensure_dir(out_dir)

    out_filename = getattr(config, "long_form_output_filename", "match_highlights.mp4")
    output_path  = out_dir / out_filename

    # Probe source video
    try:
        profile = probe_video_profile(source_path)
        duration_sec = float(profile.get("duration_sec") or profile.get("duration_seconds", 0.0))
        if duration_sec < 300.0:
            return _error_result("source_video_too_short_for_long_form")
    except Exception as exc:
        return _error_result(f"video_probe_failed: {exc}")

    audio_info = probe_source_audio(source_path)
    has_audio  = bool(audio_info.get("has_audio"))

    # 1. Build ranked catalog from packaged events
    catalog = build_match_clip_catalog(packaged_events, config)
    if not catalog:
        return _error_result("no_events_available_for_long_form")

    # 2. Plan segments targeting 660–780 s
    segments, warnings = plan_long_form_segments(
        catalog=catalog,
        match_duration_sec=duration_sec,
        config=config,
    )
    if not segments:
        return _error_result("no_segments_after_planning")

    # 3. Ask Claude for per-segment speed plan (falls back to rule table)
    render_plan: list[dict[str, Any]] | None = None
    if getattr(config, "lf_speed_ramping_enabled", True):
        try:
            from .claude_intelligence import generate_segment_render_plan
            rp_result = generate_segment_render_plan(segments, config)
            render_plan = rp_result.get("segments")
        except Exception as _rp_exc:
            logger.warning("render plan generation failed (%s) — skipping speed ramp", _rp_exc)

    # 4. Render — concat all segments from source video
    result = render_long_form_assembly(
        source_path=source_path,
        segments=segments,
        output_path=output_path,
        has_audio=has_audio,
        config=config,
        render_plan=render_plan,
    )
    result["warnings"] = warnings + result.get("warnings", [])
    if job_dir:
        result["job_dir"] = str(job_dir)
    return result


# ── Step 1: Build catalog ─────────────────────────────────────────────────────

def build_match_clip_catalog(
    packaged_events: list[dict[str, Any]],
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Rank events by type priority and quality score for long-form inclusion."""
    catalog: list[dict[str, Any]] = []
    for ev in packaged_events:
        etype      = str(ev.get("event_type_label", "unresolved_or_ambiguous_action"))
        priority   = _EVENT_PRIORITY.get(etype, 8)
        quality    = float(
            ev.get("packaging_quality_score",
            ev.get("render_readiness_score",
            ev.get("score", 0.5))) or 0.5
        )
        start_sec  = float(ev.get("clip_start_sec", ev.get("source_start_sec", 0.0)))
        end_sec    = float(ev.get("clip_end_sec",   ev.get("source_end_sec",   0.0)))
        peak_sec   = float(ev.get("clip_peak_sec",  (start_sec + end_sec) / 2.0))

        if quality < _MIN_IMPORTANCE_SCORE and priority > 4:
            continue  # skip low-quality non-critical events

        catalog.append({
            "event_id":      str(ev.get("event_id", "")),
            "candidate_key": str(ev.get("candidate_key", "")),
            "event_type":    etype,
            "priority":      priority,
            "quality":       quality,
            "start_sec":     start_sec,
            "end_sec":       end_sec,
            "peak_sec":      peak_sec,
            "duration_sec":  max(end_sec - start_sec, 0.0),
            # Pass-through Claude enrichments
            "goal_scored":   bool(ev.get("claude_goal_scored", etype == "likely_goal_moment")),
            "scoreboard":    ev.get("claude_scoreboard_text", ev.get("new_score", "")),
            "caption":       ev.get("claude_primary_caption", ""),
        })

    # Sort: priority first (0=goal), then quality descending, then time
    catalog.sort(key=lambda c: (c["priority"], -c["quality"], c["start_sec"]))
    return catalog


# ── Step 2: Plan segments ─────────────────────────────────────────────────────

def plan_long_form_segments(
    catalog: list[dict[str, Any]],
    match_duration_sec: float,
    config: PipelineConfig,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Select and pad event windows to fill the target 11–13 minute duration.

    Rules:
    - ALL goals are always included
    - ALL shots on goal are included when budget allows
    - Dribbles, saves, crosses fill the remaining budget
    - Each segment gets context padding (pre + post)
    - Overlapping/adjacent segments are merged
    """
    target_min = float(getattr(config, "long_form_target_duration_min_sec", 660.0))
    target_max = float(getattr(config, "long_form_target_duration_max_sec", 780.0))
    pre_pad    = float(getattr(config, "long_form_buffer_sec",     _DEFAULT_CONTEXT_PRE))
    post_pad   = float(getattr(config, "long_form_max_buffer_sec", _DEFAULT_CONTEXT_POST))
    # cap the post_pad to a sensible value
    post_pad   = min(post_pad, _DEFAULT_CONTEXT_POST)
    pre_pad    = min(pre_pad,  _DEFAULT_CONTEXT_PRE)

    warnings: list[str] = []
    selected: list[dict[str, Any]] = []
    total_duration = 0.0

    # Pass 1: force-include all goals
    for item in catalog:
        if item["goal_scored"] or item["event_type"] == "likely_goal_moment":
            seg = _make_segment(item, pre_pad, post_pad, match_duration_sec)
            selected.append(seg)
            total_duration += seg["seg_duration_sec"]

    # Pass 2: fill remaining budget with high-priority events
    included_ids = {s["event_id"] for s in selected}
    for item in catalog:
        if item["event_id"] in included_ids:
            continue
        if total_duration >= target_max:
            break
        seg = _make_segment(item, pre_pad, post_pad, match_duration_sec)
        if total_duration + seg["seg_duration_sec"] <= target_max:
            selected.append(seg)
            included_ids.add(item["event_id"])
            total_duration += seg["seg_duration_sec"]

    if total_duration < target_min:
        warnings.append(f"long_form_below_target_min: {total_duration:.0f}s < {target_min:.0f}s")
    if total_duration > target_max:
        warnings.append(f"long_form_above_target_max: {total_duration:.0f}s > {target_max:.0f}s")

    # Sort chronologically and merge overlaps
    selected.sort(key=lambda s: s["seg_start_sec"])
    merged = _merge_overlapping_segs(selected)
    return merged, warnings


def _make_segment(
    item: dict[str, Any],
    pre_pad: float,
    post_pad: float,
    match_duration_sec: float,
) -> dict[str, Any]:
    start = max(0.0, item["start_sec"] - pre_pad)
    end   = min(match_duration_sec, item["end_sec"] + post_pad)
    return {
        **item,
        "seg_start_sec":    round(start, 3),
        "seg_end_sec":      round(end,   3),
        "seg_duration_sec": round(max(end - start, 0.0), 3),
    }


def _merge_overlapping_segs(
    segments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge temporally overlapping or adjacent segments."""
    if not segments:
        return []
    merged = [dict(segments[0])]
    for seg in segments[1:]:
        last = merged[-1]
        if seg["seg_start_sec"] <= last["seg_end_sec"] + 1.0:
            # extend
            last["seg_end_sec"]      = max(last["seg_end_sec"], seg["seg_end_sec"])
            last["seg_duration_sec"] = round(last["seg_end_sec"] - last["seg_start_sec"], 3)
            # keep highest-priority caption
            if seg.get("priority", 9) < last.get("priority", 9):
                last["caption"]   = seg["caption"]
                last["event_type"] = seg["event_type"]
        else:
            merged.append(dict(seg))
    return merged


# ── Step 3: Render ────────────────────────────────────────────────────────────

def _build_atempo_chain(speed: float) -> str:
    """Build an ffmpeg atempo filter chain for the given speed multiplier.

    atempo only accepts [0.5, 2.0]; chain multiple filters for values outside
    that range (e.g. 2.5x → atempo=2.0,atempo=1.25).
    """
    if abs(speed - 1.0) < 0.001:
        return ""
    filters: list[str] = []
    remaining = speed
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining:.4f}")
    return ",".join(filters)


def render_long_form_assembly(
    *,
    source_path: Path,
    segments: list[dict[str, Any]],
    output_path: Path,
    has_audio: bool,
    config: PipelineConfig,
    render_plan: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Concatenate source-video segments into one long-form MP4 via ffmpeg.

    Uses a concat-demuxer approach:
    1. Extract each segment to a temp file
    2. Write a concat list
    3. Mux into the final output with H.264 + AAC

    Audio: original crowd/stadium audio is preserved (copyright-safe).
    """
    blockers: list[str]  = []
    warnings: list[str]  = []
    segment_files: list[Path] = []

    # Build event_id → speed_multiplier lookup from the render plan
    speed_lookup: dict[str, float] = {}
    if render_plan:
        for rp in render_plan:
            speed_lookup[str(rp.get("event_id", ""))] = float(rp.get("speed_multiplier", 1.0))

    with tempfile.TemporaryDirectory(prefix="omega_lf_") as tmp_dir:
        tmp = Path(tmp_dir)

        for idx, seg in enumerate(segments):
            seg_path = tmp / f"seg_{idx:04d}.mp4"
            seg_speed = speed_lookup.get(str(seg.get("event_id", "")), 1.0)
            ok = _extract_segment(
                source_path=source_path,
                start_sec=seg["seg_start_sec"],
                end_sec=seg["seg_end_sec"],
                output_path=seg_path,
                has_audio=has_audio,
                config=config,
                speed_multiplier=seg_speed,
            )
            if ok:
                segment_files.append(seg_path)
            else:
                warnings.append(f"segment_{idx}_extraction_failed")

        if not segment_files:
            return _error_result("all_segment_extractions_failed")

        # Write concat list
        concat_list = tmp / "concat.txt"
        with open(concat_list, "w", encoding="utf-8") as f:
            for sp in segment_files:
                f.write(f"file '{sp.as_posix()}'\n")

        # Final mux
        success = _concat_segments(
            concat_list=concat_list,
            output_path=output_path,
            has_audio=has_audio,
            config=config,
        )
        if not success:
            return _error_result("ffmpeg_concat_failed")

    # Probe output duration
    try:
        out_profile = probe_video_profile(output_path)
        out_duration = float(out_profile.get("duration_sec") or profile.get("duration_seconds", 0.0))
    except Exception:
        out_duration = 0.0

    return {
        "output_path":    str(output_path),
        "output_exists":  output_path.exists(),
        "duration_sec":   round(out_duration, 2),
        "segment_count":  len(segment_files),
        "blockers":       blockers,
        "warnings":       warnings,
    }


def _extract_segment(
    *,
    source_path: Path,
    start_sec: float,
    end_sec: float,
    output_path: Path,
    has_audio: bool,
    config: PipelineConfig,
    speed_multiplier: float = 1.0,
) -> bool:
    """Extract one time segment from the source video, optionally speed-ramped."""
    duration = max(end_sec - start_sec, 0.1)
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(round(start_sec, 3)),
        "-i", str(source_path),
        "-t",  str(round(duration, 3)),
    ]

    use_speed = abs(speed_multiplier - 1.0) > 0.01
    if use_speed:
        # setpts=PTS/speed makes video faster (speed>1) or slower (speed<1)
        vf = f"setpts=PTS/{speed_multiplier:.4f}"
        cmd += ["-vf", vf]

    cmd += [
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
    ]

    use_audio = has_audio and getattr(config, "rg5_audio_enabled", True)
    if use_audio:
        atempo = _build_atempo_chain(speed_multiplier)
        if use_speed and atempo:
            cmd += ["-af", atempo]
        cmd += ["-c:a", "aac", "-b:a", "128k"]
    else:
        cmd += ["-an"]

    cmd += ["-movflags", "+faststart", str(output_path)]

    try:
        result = subprocess.run(
            cmd, capture_output=True, timeout=120, check=False
        )
        return result.returncode == 0 and output_path.exists()
    except Exception as exc:
        logger.warning("Segment extraction failed (%s–%s): %s", start_sec, end_sec, exc)
        return False


def _concat_segments(
    *,
    concat_list: Path,
    output_path: Path,
    has_audio: bool,
    config: PipelineConfig,
) -> bool:
    """Concatenate pre-extracted segment files using ffmpeg concat demuxer."""
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list),
        "-c:v", "libx264",
        "-preset", getattr(config, "rg5_cinematic_preset", "medium"),
        "-crf", str(getattr(config, "rg5_cinematic_crf", 20)),
        "-movflags", "+faststart",
    ]
    if has_audio and getattr(config, "rg5_audio_enabled", True):
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    else:
        cmd += ["-an"]
    cmd.append(str(output_path))

    try:
        result = subprocess.run(
            cmd, capture_output=True, timeout=600, check=False
        )
        if result.returncode != 0:
            logger.error("ffmpeg concat failed: %s", result.stderr.decode(errors="replace")[-500:])
        return result.returncode == 0 and output_path.exists()
    except Exception as exc:
        logger.error("Concat mux error: %s", exc)
        return False


# ── Helpers ───────────────────────────────────────────────────────────────────

def _disabled_result() -> dict[str, Any]:
    return {
        "output_path":   "",
        "output_exists": False,
        "duration_sec":  0.0,
        "segment_count": 0,
        "blockers":      ["long_form_disabled"],
        "warnings":      [],
    }


def _error_result(reason: str) -> dict[str, Any]:
    return {
        "output_path":   "",
        "output_exists": False,
        "duration_sec":  0.0,
        "segment_count": 0,
        "blockers":      [reason],
        "warnings":      [],
    }
