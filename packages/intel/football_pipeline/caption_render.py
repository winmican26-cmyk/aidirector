from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Optional

import cv2

from .caption_presets import get_caption_preset
from .config import PipelineConfig


def build_caption_text(clip_product: dict[str, Any]) -> list[str]:
    product_type = str(clip_product.get("product_type", "clip"))
    change = clip_product.get("confirmed_score_change_used") or {}
    score_after = change.get("new_score")
    if product_type == "localized_action_clip":
        return ["SPORTING", "GOAL", str(score_after or "1-0")]
    if product_type == "celebration_clip":
        return ["CROWD", "GOES", "WILD"]
    if product_type == "replay_like_candidate":
        return ["ONE MORE", "LOOK", "AT IT"]
    if product_type == "save_candidate_clip":
        return ["BIG SAVE", "KEEPS IT", "OUT"]
    if product_type == "near_miss_candidate_clip":
        return ["SO CLOSE", "NOT THIS", "TIME"]
    if product_type == "blocked_shot_candidate_clip":
        return ["SHOT BLOCKED", "BIG STOP", "IN TRAFFIC"]
    return ["MATCH", "MOMENT"]


def _fit_lines(lines: list[str], max_lines: int) -> list[str]:
    clipped = [line.strip().upper() for line in lines if line and line.strip()]
    if not clipped:
        return ["MATCH MOMENT"]
    return clipped[:max_lines]


def _line_positions(frame_h: int, line_count: int, config: PipelineConfig, font_scale: float) -> list[int]:
    line_height = int(round(80 * font_scale))
    if config.caption_position == "center":
        start_y = int(round((frame_h / 2.0) - (line_height * (line_count - 1) / 2.0)))
    else:
        start_y = int(round(frame_h - config.caption_safe_margin_y - (line_height * (line_count - 1))))
    return [start_y + idx * line_height for idx in range(line_count)]


def _draw_line(
    frame,
    *,
    text: str,
    x: int,
    y: int,
    font_scale: float,
    text_color: tuple[int, int, int],
    stroke_color: tuple[int, int, int],
    shadow_color: tuple[int, int, int],
    stroke_thickness: int,
    shadow_offset: int,
) -> None:
    font = cv2.FONT_HERSHEY_TRIPLEX
    shadow_xy = (x + shadow_offset, y + shadow_offset)
    cv2.putText(frame, text, shadow_xy, font, font_scale, shadow_color, max(1, stroke_thickness), cv2.LINE_AA)
    cv2.putText(frame, text, (x, y), font, font_scale, stroke_color, max(1, stroke_thickness), cv2.LINE_AA)
    cv2.putText(frame, text, (x, y), font, font_scale, text_color, max(1, stroke_thickness // 2), cv2.LINE_AA)


def render_captioned_clip(
    clip_path: str | Path,
    output_path: str | Path,
    *,
    text_lines: list[str],
    preset_name: str,
    config: PipelineConfig,
) -> dict[str, Any]:
    clip_path = str(clip_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    preset = get_caption_preset(preset_name)
    cap = cv2.VideoCapture(clip_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open clip for caption rendering: {clip_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    writer_path = output_path.with_name(f"{output_path.stem}.silent_tmp.mp4")
    writer = cv2.VideoWriter(
        str(writer_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (frame_w, frame_h),
    )

    lines = _fit_lines(text_lines, config.caption_max_lines)
    font_scale = float(config.caption_font_scale or preset.default_font_scale)
    ys = _line_positions(frame_h, len(lines), config, font_scale)
    placement = {
        "position": config.caption_position,
        "safe_margin_x": config.caption_safe_margin_x,
        "safe_margin_y": config.caption_safe_margin_y,
        "font_scale": font_scale,
        "max_lines": config.caption_max_lines,
    }

    while True:
        ok, frame = cap.read()
        if not ok or frame is None:
            break
        for idx, line in enumerate(lines):
            color = preset.line_colors[min(idx, len(preset.line_colors) - 1)]
            text_size, _ = cv2.getTextSize(line, cv2.FONT_HERSHEY_TRIPLEX, font_scale, max(1, config.caption_stroke_thickness))
            x = max(config.caption_safe_margin_x, int((frame_w - text_size[0]) / 2))
            _draw_line(
                frame,
                text=line,
                x=x,
                y=ys[idx],
                font_scale=font_scale,
                text_color=color,
                stroke_color=preset.stroke_color,
                shadow_color=preset.shadow_color,
                stroke_thickness=config.caption_stroke_thickness,
                shadow_offset=config.caption_shadow_offset,
            )
        writer.write(frame)

    writer.release()
    cap.release()

    audio_mode = "video_only_fallback"
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(writer_path),
            "-i",
            clip_path,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0?",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        audio_mode = "audio_muxed"
    except Exception:
        writer_path.replace(output_path)
    finally:
        if writer_path.exists():
            try:
                writer_path.unlink()
            except OSError:
                pass

    if not output_path.exists():
        raise RuntimeError(f"Captioned clip was not created: {output_path}")

    return {
        "caption_preset_used": preset_name,
        "text_rendered": lines,
        "placement_used": placement,
        "output_path": str(output_path),
        "audio_mode": audio_mode,
    }


def build_caption_render_report(
    *,
    file_used: str,
    rendered_products: list[dict[str, Any]],
) -> dict[str, Any]:
    selected_copy = {}
    for item in rendered_products:
        product_type = ((item.get("clip_product_used") or {}).get("product_type")) or "unknown"
        selected_copy[product_type] = {
            "caption_candidates_considered": item.get("caption_candidates_considered", []),
            "selected_caption_copy": item.get("selected_caption_copy") or item.get("text_rendered"),
            "copy_selection_rationale": item.get("copy_selection_rationale"),
            "caption_preset_used": item.get("caption_preset_used"),
        }
    return {
        "file_used": file_used,
        "rendered_products": rendered_products,
        "selected_caption_copy": selected_copy,
    }
