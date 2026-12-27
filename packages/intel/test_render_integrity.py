from pathlib import Path
import json
import tempfile

from football_pipeline.render_integrity import audit_render_integrity


def test_missing_source_video_fails():
    with tempfile.TemporaryDirectory() as td:
        clip = Path(td) / "clip.mp4"
        clip.write_bytes(b"fake")
        result = audit_render_integrity(
            source_video_path=Path(td) / "missing.mp4",
            clip_path=clip,
            source_start_sec=0.0,
            source_end_sec=12.0,
            work_dir=td,
        )
        assert result.passed is False
        assert result.failure_reason == "missing_source_video"


def test_missing_rendered_clip_fails():
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "src.mp4"
        src.write_bytes(b"fake")
        result = audit_render_integrity(
            source_video_path=src,
            clip_path=Path(td) / "missing_clip.mp4",
            source_start_sec=0.0,
            source_end_sec=12.0,
            work_dir=td,
        )
        assert result.passed is False
        assert result.failure_reason == "missing_rendered_clip"
