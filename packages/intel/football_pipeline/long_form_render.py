from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import cv2

from football_pipeline.audio_processing import probe_source_audio
from football_pipeline.io import ensure_dir, probe_video_profile


def render_long_form_variants(
    *,
    source_video_path: str | Path,
    sequence_results: list[dict[str, Any]],
    output_dir: str | Path,
    config: Any,
) -> dict[str, Any]:
    source_video_path = Path(source_video_path)
    output_dir = Path(output_dir)
    ensure_dir(output_dir)

    variant_outputs: list[dict[str, Any]] = []
    blockers: list[str] = []
    for variant_index, sequence in enumerate(sequence_results, start=1):
        output_path = output_dir / f"long_form_variant_{variant_index}.mp4"
        render_result = render_long_form_variant(
            source_video_path=source_video_path,
            sequence_result=sequence,
            output_path=output_path,
            config=config,
        )
        variant_outputs.append(render_result)
        blockers.extend(render_result.get("blockers", []))

    return {
        "variant_outputs": variant_outputs,
        "blockers": blockers,
    }


def render_long_form_variant(
    *,
    source_video_path: str | Path,
    sequence_result: dict[str, Any],
    output_path: str | Path,
    config: Any,
) -> dict[str, Any]:
    source_video_path = Path(source_video_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    segments = list(sequence_result.get("segments", []))
    blockers = list(sequence_result.get("blockers", []))
    if not source_video_path.exists():
        return {"output_path": str(output_path), "blockers": ["source_video_not_found"], "audio_present": False}
    if blockers:
        return {"output_path": str(output_path), "blockers": blockers, "audio_present": False}
    if not segments:
        return {"output_path": str(output_path), "blockers": ["no_long_form_segments"], "audio_present": False}

    profile = probe_video_profile(source_video_path)
    width, height = _resolve_target_resolution(profile)
    source_audio = probe_source_audio(source_video_path)
    has_audio = bool(source_audio.get("has_audio"))

    with tempfile.TemporaryDirectory(prefix="long_form_rg9_") as tmp_dir:
        temp_dir = Path(tmp_dir)
        segment_files: list[Path] = []
        for index, segment in enumerate(segments):
            segment_path = temp_dir / f"segment_{index:03d}.mp4"
            start_sec = float(segment.get("long_form_start_sec", 0.0) or 0.0)
            end_sec = float(segment.get("long_form_end_sec", 0.0) or 0.0)
            if end_sec <= start_sec:
                continue
            success = _extract_segment(
                source_video_path=source_video_path,
                segment_path=segment_path,
                start_sec=start_sec,
                end_sec=end_sec,
                width=width,
                height=height,
                fps=float(profile.get("fps", 30.0) or 30.0),
                include_audio=has_audio,
                normalize_audio=bool(config.long_form_enable_audio_normalization),
                enable_transitions=bool(config.long_form_enable_transitions),
            )
            if success and segment_path.exists():
                segment_files.append(segment_path)

        if not segment_files:
            return {"output_path": str(output_path), "blockers": ["no_renderable_long_form_segments"], "audio_present": False}

        concat_success = _concat_segments(segment_files, output_path)
        if not concat_success:
            return {"output_path": str(output_path), "blockers": ["long_form_concat_failed"], "audio_present": False}

    rendered_profile = probe_video_profile(output_path)
    rendered_audio = probe_source_audio(output_path)
    return {
        "variant_name": sequence_result.get("variant_name"),
        "output_path": str(output_path),
        "output_filename": output_path.name,
        "duration_sec": float(rendered_profile.get("duration_seconds", 0.0) or 0.0),
        "width": int(rendered_profile.get("width", width) or width),
        "height": int(rendered_profile.get("height", height) or height),
        "fps": float(rendered_profile.get("fps", 30.0) or 30.0),
        "clip_count": len(segment_files),
        "audio_present": bool(rendered_audio.get("has_audio")),
        "blockers": [],
    }


def _resolve_target_resolution(profile: dict[str, Any]) -> tuple[int, int]:
    if bool(profile.get("is_portrait")):
        return 1080, 1920
    return 1920, 1080


def _extract_segment(
    *,
    source_video_path: Path,
    segment_path: Path,
    start_sec: float,
    end_sec: float,
    width: int,
    height: int,
    fps: float,
    include_audio: bool,
    normalize_audio: bool,
    enable_transitions: bool,
) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    duration = max(0.1, end_sec - start_sec)
    vf_chain = [
        f"scale={width}:{height}:force_original_aspect_ratio=decrease",
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black",
        f"fps={max(24.0, fps):.3f}",
    ]
    if enable_transitions and duration > 1.0:
        fade_dur = min(0.25, duration / 4.0)
        vf_chain.append(f"fade=t=in:st=0:d={fade_dur:.3f}")
        vf_chain.append(f"fade=t=out:st={max(0.0, duration - fade_dur):.3f}:d={fade_dur:.3f}")

    if ffmpeg:
        cmd = [
            ffmpeg,
            "-y",
            "-ss",
            f"{start_sec:.3f}",
            "-to",
            f"{end_sec:.3f}",
            "-i",
            str(source_video_path),
            "-vf",
            ",".join(vf_chain),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
        ]
        if include_audio:
            if normalize_audio:
                cmd.extend(["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"])
            cmd.extend(["-c:a", "aac", "-b:a", "128k"])
        else:
            cmd.append("-an")
        cmd.append(str(segment_path))
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
            if result.returncode == 0 and segment_path.exists():
                return True
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass

    return _extract_segment_cv2(
        source_video_path=source_video_path,
        segment_path=segment_path,
        start_sec=start_sec,
        end_sec=end_sec,
        width=width,
        height=height,
        fps=max(24.0, fps),
    )


def _extract_segment_cv2(
    *,
    source_video_path: Path,
    segment_path: Path,
    start_sec: float,
    end_sec: float,
    width: int,
    height: int,
    fps: float,
) -> bool:
    cap = cv2.VideoCapture(str(source_video_path))
    if not cap.isOpened():
        return False
    source_fps = cap.get(cv2.CAP_PROP_FPS) or fps
    start_frame = max(0, int(round(start_sec * source_fps)))
    end_frame = max(start_frame + 1, int(round(end_sec * source_fps)))
    writer = cv2.VideoWriter(
        str(segment_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (width, height),
    )
    frame_idx = 0
    success = False
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_idx >= end_frame:
            break
        if frame_idx >= start_frame:
            writer.write(_fit_frame(frame, width, height))
            success = True
        frame_idx += 1
    cap.release()
    writer.release()
    return success and segment_path.exists()


def _fit_frame(frame: Any, width: int, height: int) -> Any:
    frame_h, frame_w = frame.shape[:2]
    scale = min(width / max(frame_w, 1), height / max(frame_h, 1))
    resized = cv2.resize(frame, (max(1, int(frame_w * scale)), max(1, int(frame_h * scale))))
    canvas = resized.copy()
    canvas = cv2.resize(canvas, (width, height))
    canvas[:] = 0
    y_offset = max(0, (height - resized.shape[0]) // 2)
    x_offset = max(0, (width - resized.shape[1]) // 2)
    canvas[y_offset:y_offset + resized.shape[0], x_offset:x_offset + resized.shape[1]] = resized
    return canvas


def _concat_segments(segment_files: list[Path], output_path: Path) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as handle:
            for segment_file in segment_files:
                handle.write(f"file '{str(segment_file).replace('\\', '/')}'\n")
            concat_list = Path(handle.name)
        try:
            result = subprocess.run(
                [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(output_path)],
                capture_output=True,
                text=True,
                timeout=240,
            )
            if result.returncode == 0 and output_path.exists():
                return True
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
        finally:
            concat_list.unlink(missing_ok=True)

    return _concat_segments_cv2(segment_files, output_path)


def _concat_segments_cv2(segment_files: list[Path], output_path: Path) -> bool:
    if not segment_files:
        return False
    first = cv2.VideoCapture(str(segment_files[0]))
    if not first.isOpened():
        return False
    fps = first.get(cv2.CAP_PROP_FPS) or 30.0
    width = int(first.get(cv2.CAP_PROP_FRAME_WIDTH) or 1920)
    height = int(first.get(cv2.CAP_PROP_FRAME_HEIGHT) or 1080)
    first.release()
    writer = cv2.VideoWriter(str(output_path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    wrote = False
    for segment_file in segment_files:
        cap = cv2.VideoCapture(str(segment_file))
        if not cap.isOpened():
            continue
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            writer.write(frame)
            wrote = True
        cap.release()
    writer.release()
    return wrote and output_path.exists()
