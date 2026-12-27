"""
OmegaClips — Minimal Runner to Produce Real MP4 Outputs

Usage:
    python run_pipeline.py [path/to/video.mp4]

Requirements:
    - ffmpeg installed and in PATH
    - A source video file (MP4, MOV, AVI)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def find_test_video() -> str | None:
    """Look for a video file in test_input/ or common locations."""
    candidates = [
        PROJECT_ROOT / "test_input",
        PROJECT_ROOT / "uploads",
        PROJECT_ROOT / "workspace",
    ]
    extensions = (".mp4", ".MP4", ".mov", ".MOV", ".avi", ".AVI")

    for candidate_dir in candidates:
        if candidate_dir.is_dir():
            for ext in extensions:
                matches = list(candidate_dir.glob(f"*{ext}"))
                if matches:
                    return str(matches[0])
    return None


def print_banner():
    print("=" * 60)
    print("  OmegaClips — Football Highlight Pipeline Runner")
    print("=" * 60)
    print()


def print_section(title: str):
    print(f"\n{'-' * 50}")
    print(f"  {title}")
    print(f"{'-' * 50}")


def run_pipeline(source_video: str):
    """Run the full pipeline and produce real MP4 outputs."""
    print_banner()

    source_path = Path(source_video)
    if not source_path.exists():
        print(f"[ERROR] Source video not found: {source_video}")
        sys.exit(1)

    print(f"[VIDEO] Source: {source_video} ({source_path.stat().st_size / (1024*1024):.1f} MB)")

    # ── Claude AI key (optional — enables viral captions + vision detection) ─
    import os as _os
    _claude_key = _os.getenv("ANTHROPIC_API_KEY", "")
    if _claude_key:
        print(f"[AI]    Claude AI enabled (viral captions + event detection)")
    else:
        print(f"[AI]    Claude AI disabled (set ANTHROPIC_API_KEY to enable)")

    # ── Configuration ──────────────────────────────────────────────
    workspace_dir = PROJECT_ROOT / "workspace"

    cfg = PipelineConfig(
        explicit_input_path=str(source_path),
        workspace_dir=workspace_dir,

        # Use synthetic mode for instant results
        pipeline_execution_mode="debug_synthetic",
        truth_source_tracking_enabled=True,
        demo_mode_enabled=True,
        demo_query_boost_enabled=True,
        demo_skip_scoreboard_ocr=True,

        # Processing speed
        sample_fps=2.0,  # Lower = faster. Increase to 4.0+ for quality.
        target_shorts=8,  # Max clips to produce

        # Non-overlapping clips
        min_gap_between_clips=10.0,
        min_clip_len=7.0,
        max_clip_len=12.0,

        # Enable all render/publish steps
        final_render_export_enabled=True,
        render_execution_enabled=True,
        publishing_layer_enabled=True,
        direct_publishing_enabled=True,
        youtube_preview_only_enabled=True,

        # Scoring thresholds (relaxed for test runs)
        min_goal_score=0.50,
        min_overall_event_score=0.45,
        minimum_render_readiness_threshold=0.45,
        warning_render_readiness_threshold=0.35,
        suppression_render_readiness_threshold=0.20,

        # Cinematic quality
        rg5_cinematic_mode=True,
        rg5_audio_enabled=True,
        rg5_target_bitrate="10M",

        # Clip packaging duration
        highlight_packaging_min_duration=7.0,
        highlight_packaging_max_duration=12.0,

        # Long-form 11–13 min match video
        long_form_enabled=True,
        long_form_target_duration_min_sec=660.0,
        long_form_target_duration_max_sec=780.0,

        # Claude AI integration — activated by ANTHROPIC_API_KEY env var
        claude_api_key=_claude_key or None,
        claude_vision_enabled=bool(_claude_key),
        claude_caption_enabled=bool(_claude_key),
        claude_query_engine_enabled=bool(_claude_key),
    )

    # ── Run Pipeline ───────────────────────────────────────────────
    print_section("Starting Pipeline")
    start_time = time.time()

    orchestrator = FootballPipelineOrchestrator(cfg=cfg)

    try:
        result = orchestrator.run_full_pipeline(str(source_path))
    except Exception as e:
        print(f"\n[ERROR] Pipeline error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    elapsed = time.time() - start_time

    # ── Results ────────────────────────────────────────────────────
    print_section("Pipeline Complete")
    print(f"[TIME] {elapsed:.1f}s")
    print(f"[JOB] {result.get('job_dir', 'unknown')}")

    status = result.get("status", "unknown")
    blockers = result.get("blockers", [])
    if blockers:
        print(f"[WARN] Blockers: {', '.join(blockers)}")

    if status == "failed":
        print(f"\n[FAILED] Pipeline failed: {result.get('error', 'unknown error')}")
        sys.exit(1)

    # Key metrics
    total = result.get("total_clips", 0)
    rendered = result.get("rendered_clips", 0)
    publish_ready = result.get("publish_ready", 0)

    print(f"\n[RESULTS]")
    print(f"   Total events:        {total}")
    print(f"   Rendered clips:      {rendered}")
    print(f"   Publish-ready:       {publish_ready}")

    # ── Find MP4 Files ─────────────────────────────────────────────
    print_section("Rendered Outputs")

    output_files = result.get("output_files", [])
    exports_dir = result.get("exports_dir", "")

    if output_files:
        total_size = 0
        for mp4_path in output_files:
            mp4 = Path(mp4_path)
            if mp4.exists():
                size_mb = mp4.stat().st_size / (1024 * 1024)
                total_size += size_mb
                print(f"   [CLIP] {mp4.name:40s} {size_mb:>6.1f} MB")
            else:
                print(f"   [WARN] {mp4.name:40s} (not found)")
        print(f"\n   Total: {len(output_files)} clips, {total_size:.1f} MB")
    elif exports_dir:
        exports = Path(exports_dir)
        if exports.exists():
            mp4s = sorted(exports.glob("*.mp4"))
            if mp4s:
                total_size = 0
                for mp4 in mp4s:
                    size_mb = mp4.stat().st_size / (1024 * 1024)
                    total_size += size_mb
                    print(f"   [CLIP] {mp4.name:40s} {size_mb:>6.1f} MB")
                print(f"\n   Total: {len(mp4s)} clips, {total_size:.1f} MB")
            else:
                print("   No MP4 files found in exports directory.")
                print("   Check debug logs for render errors.")
        else:
            print(f"   Exports directory does not exist: {exports}")
    else:
        print("   No outputs directory found.")

    # ── Long-Form Match Video ──────────────────────────────────────
    lf_path = result.get("long_form_output", "")
    if lf_path and Path(lf_path).exists():
        lf_dur = result.get("long_form_duration_sec", 0.0)
        lf_segs = result.get("long_form_segment_count", 0)
        lf_size = Path(lf_path).stat().st_size / (1024 * 1024)
        print_section("Long-Form Match Video (11–13 min)")
        print(f"   [LONG] {Path(lf_path).name:40s} {lf_size:>6.1f} MB")
        print(f"   Duration: {lf_dur:.0f}s  |  Segments: {lf_segs}")
    elif result.get("long_form_blockers"):
        print_section("Long-Form Match Video")
        print(f"   [SKIP] Blockers: {result['long_form_blockers']}")

    # ── Key Artifacts ──────────────────────────────────────────────
    print_section("Key Artifacts")
    job_dir = Path(result.get("job_dir", ""))
    debug_dir = job_dir / "debug"
    artifacts = [
        ("ball_tracking", debug_dir / "ball_tracking_summary.json"),
        ("event_typing", debug_dir / "event_typing_summary.json"),
        ("highlight_packaging", debug_dir / "highlight_packaging_summary.json"),
        ("smart_crop_framing", debug_dir / "smart_crop_framing_summary.json"),
        ("render_composition", debug_dir / "render_composition_summary.json"),
        ("caption_generation", debug_dir / "caption_generation_summary.json"),
        ("final_render_plan", debug_dir / "final_render_plan_summary.json"),
        ("render_execution", debug_dir / "render_execution_summary.json"),
        ("publishing_metadata", debug_dir / "publishing_metadata_summary.json"),
        ("long_form_assembly", debug_dir / "long_form_assembly_summary.json"),
        ("pipeline_summary", job_dir / "pipeline_summary.json"),
    ]
    for name, path in artifacts:
        exists = "[OK]" if path.exists() else "[FAIL]"
        print(f"   {exists} {name}: {path}")

    print()
    print("=" * 60)
    print("  Done. Check the exports folder for your clips.")
    print("=" * 60)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        video_path = sys.argv[1]
    else:
        print("Usage: python run_pipeline.py [path/to/video.mp4]")
        print()
        found = find_test_video()
        if found:
            print(f"Found video: {found}")
            resp = input("Use this video? [Y/n] ").strip().lower()
            if resp in ("", "y", "yes"):
                video_path = found
            else:
                sys.exit(0)
        else:
            print("No video found in test_input/, uploads/, or workspace/")
            print("Place a video file and run: python run_pipeline.py path/to/video.mp4")
            sys.exit(1)

    run_pipeline(video_path)
