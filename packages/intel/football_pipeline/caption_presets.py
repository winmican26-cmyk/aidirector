from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CaptionPreset:
    name: str
    line_colors: tuple[tuple[int, int, int], ...]
    emphasis_color: tuple[int, int, int]
    stroke_color: tuple[int, int, int]
    shadow_color: tuple[int, int, int]
    default_position: str
    default_font_scale: float


PRESETS: dict[str, CaptionPreset] = {
    "white_green_white": CaptionPreset(
        name="white_green_white",
        line_colors=((255, 255, 255), (80, 255, 120), (255, 255, 255)),
        emphasis_color=(80, 255, 120),
        stroke_color=(0, 0, 0),
        shadow_color=(0, 0, 0),
        default_position="lower_third",
        default_font_scale=2.2,
    ),
    "brown_white_brown": CaptionPreset(
        name="brown_white_brown",
        line_colors=((74, 114, 168), (255, 255, 255), (74, 114, 168)),
        emphasis_color=(255, 255, 255),
        stroke_color=(0, 0, 0),
        shadow_color=(32, 32, 32),
        default_position="lower_third",
        default_font_scale=2.2,
    ),
    "all_white": CaptionPreset(
        name="all_white",
        line_colors=((255, 255, 255), (255, 255, 255), (255, 255, 255)),
        emphasis_color=(255, 255, 255),
        stroke_color=(0, 0, 0),
        shadow_color=(0, 0, 0),
        default_position="lower_third",
        default_font_scale=2.2,
    ),
}


def get_caption_preset(name: str) -> CaptionPreset:
    if name not in PRESETS:
        raise ValueError(f"Unsupported caption preset: {name}")
    return PRESETS[name]


def list_caption_presets() -> list[str]:
    return sorted(PRESETS)


def preset_metadata() -> dict[str, dict[str, Any]]:
    return {
        name: {
            "line_colors": preset.line_colors,
            "emphasis_color": preset.emphasis_color,
            "stroke_color": preset.stroke_color,
            "shadow_color": preset.shadow_color,
            "default_position": preset.default_position,
            "default_font_scale": preset.default_font_scale,
        }
        for name, preset in PRESETS.items()
    }
