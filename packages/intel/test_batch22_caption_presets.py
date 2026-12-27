import json
from pathlib import Path

from football_pipeline.caption_presets import get_caption_preset, list_caption_presets, preset_metadata
from football_pipeline.caption_render import build_caption_render_report
from football_pipeline.io import write_caption_render_report


def test_preset_selection_and_integrity() -> None:
    presets = list_caption_presets()
    assert "white_green_white" in presets
    assert "brown_white_brown" in presets
    assert "all_white" in presets
    preset = get_caption_preset("white_green_white")
    assert preset.default_position == "lower_third"
    meta = preset_metadata()
    assert set(meta) >= {"white_green_white", "brown_white_brown", "all_white"}


def test_report_writing_and_output_naming() -> None:
    report = build_caption_render_report(
        file_used="input/Sporting.mp4",
        rendered_products=[
            {
                "clip_product_used": {"product_type": "localized_action_clip"},
                "caption_preset_used": "white_green_white",
                "output_path": "workspace/localized_action_clip_9x16_captioned.mp4",
                "text_rendered": ["SPORTING", "GOAL", "1-0"],
                "placement_used": {"position": "lower_third"},
                "blocker": None,
            },
            {
                "clip_product_used": {"product_type": "celebration_clip"},
                "caption_preset_used": "brown_white_brown",
                "output_path": "workspace/celebration_clip_9x16_captioned.mp4",
                "text_rendered": ["CROWD", "GOES", "WILD"],
                "placement_used": {"position": "lower_third"},
                "blocker": None,
            },
        ],
    )
    out_dir = Path("temp_batch22_caption_presets")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "caption_render_report.json"
    write_caption_render_report(report_path, report)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["rendered_products"][0]["caption_preset_used"] == "white_green_white"
    assert saved["rendered_products"][0]["output_path"].endswith("localized_action_clip_9x16_captioned.mp4")
    assert saved["rendered_products"][1]["caption_preset_used"] == "brown_white_brown"


if __name__ == "__main__":
    test_preset_selection_and_integrity()
    test_report_writing_and_output_naming()
    print("PASS: test_batch22_caption_presets")
