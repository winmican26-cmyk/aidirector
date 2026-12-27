"""
Football highlight pipeline — live product entry point.

This module runs the full analysis pipeline for a single uploaded
video and returns structured results for the current job only.
"""
from pathlib import Path
from typing import Optional

import cv2
import sys

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .events import EventScorer
from .export import export_clip, write_sidecar
from .highlight_recovery import HighlightRecoveryScorer
from .highlight_review_ranker import HighlightReviewRanker
from .io import (
    append_ocr_debug_record,
    create_job_dirs,
    discover_job_clips,
    iter_sampled_frames,
    probe_video,
    save_ocr_crop,
    utc_timestamp,
    write_manifest,
    write_json,
    write_ocr_validation_report,
    write_runtime_diagnostic_report,
)
from .models import FrameContext
from .ocr_backends import NullOCREngine, auto_select_ocr_engine
from .roi_calibration import calibrate_from_video
from .scoreboard import (
    ScoreboardChangeTracker,
    ScoreboardReader,
)


def _build_scoreboard_reader(cfg: PipelineConfig) -> ScoreboardReader:
    """Build a scoreboard reader using the configured OCR backend."""
    engine = auto_select_ocr_engine(cfg.ocr_backend)
    roi = cfg.scoreboard_roi or (20, 20, 320, 120)
    return ScoreboardReader(
        ocr_engine=engine,
        roi=roi,
        upscale_factor=cfg.ocr_upscale_factor,
        blur_ksize=cfg.ocr_blur_ksize,
        use_adaptive_threshold=cfg.ocr_use_adaptive_threshold,
        adaptive_block_size=cfg.ocr_adaptive_block_size,
        adaptive_c=cfg.ocr_adaptive_c,
        min_ocr_confidence=cfg.min_ocr_confidence,
        min_parsed_score_confidence=cfg.min_parsed_score_confidence,
    )


class FootballHighlightPipeline:
    """
    Live pipeline for Batch 3.

    Uses real OCR backend (auto-detected or configured) to read
    scoreboard state from broadcast video.  Emits probable_goal
    events only when a confirmed scoreboard change is backed by
    at least one support signal.
    """

    def __init__(
        self,
        cfg: PipelineConfig,
        tracker=None,
        scoreboard_reader: Optional[ScoreboardReader] = None,
        replay_detector=None,
    ):
        self.cfg = cfg
        self.tracker = tracker
        self.scoreboard_reader = scoreboard_reader or _build_scoreboard_reader(cfg)
        self.replay_detector = replay_detector
        self.audio_analyzer = AudioAnalyzer(cfg.audio_window_sec)
        self.event_scorer = EventScorer(cfg)
        self.highlight_recovery_scorer = HighlightRecoveryScorer(cfg)
        self.highlight_review_ranker = HighlightReviewRanker(top_n=3)

    def run(self, video_path: str, job_id: str) -> dict:
        duration, fps, frame_w, frame_h = probe_video(video_path)
        paths = create_job_dirs(self.cfg.workspace_dir, job_id)

        # Audio analysis
        try:
            audio_signals = self.audio_analyzer.analyze(video_path, step_sec=self.cfg.audio_step_sec)
        except Exception:
            audio_signals = []
            warnings = ["audio_analysis_failed"]
        else:
            warnings = []

        audio_by_half_sec = {round(signal.t * 2) / 2.0: signal for signal in audio_signals}

        # Scoreboard change tracker
        change_tracker = ScoreboardChangeTracker(
            hold_sec=self.cfg.scoreboard_change_hold_sec,
            min_confidence=self.cfg.min_scoreboard_confidence,
            consensus_reads=self.cfg.scoreboard_read_consensus,
        )

        # Frame iteration with OCR
        ocr_debug_path = paths.get("ocr_debug_path")
        contexts = []
        parsed_scoreboards = 0
        confirmed_changes = 0
        frame_index_offset = 0

        for native_idx, t, frame in iter_sampled_frames(
            video_path,
            sample_fps=self.cfg.sample_fps,
            analysis_stride=self.cfg.analysis_stride,
        ):
            scoreboard, debug = self.scoreboard_reader.read(
                frame, t, frame_index=native_idx,
            )
            replay = self.replay_detector.detect(frame, t) if self.replay_detector else None
            audio = audio_by_half_sec.get(round(t * 2) / 2.0)

            if scoreboard.parse_valid:
                parsed_scoreboards += 1
            warnings.extend(scoreboard.warnings)

            # Track scoreboard changes
            change = change_tracker.update(scoreboard)
            if change is not None:
                confirmed_changes += 1
                debug.contributed_to_confirmed = True

            metadata = {}
            if change is not None:
                metadata["scoreboard_change"] = change

            contexts.append(
                FrameContext(
                    t=t,
                    tracks=[],
                    scoreboard=scoreboard,
                    replay=replay,
                    audio=audio,
                    metadata=metadata,
                )
            )

            # Write OCR debug record
            if ocr_debug_path and self.cfg.save_ocr_debug:
                debug_record = {
                    "t": round(debug.t, 3),
                    "frame_index": debug.frame_index,
                    "roi": list(debug.roi) if debug.roi else None,
                    "raw_text": debug.raw_text,
                    "normalized_text": debug.normalized_text,
                    "parsed_home": debug.parsed_home,
                    "parsed_away": debug.parsed_away,
                    "parse_valid": debug.parse_valid,
                    "ocr_confidence": round(debug.ocr_confidence, 4),
                    "backend": debug.backend,
                    "failure_reason": debug.failure_reason,
                    "contributed_to_confirmed": debug.contributed_to_confirmed,
                }
                append_ocr_debug_record(ocr_debug_path, debug_record)

            # Optionally save crop images
            if self.cfg.save_ocr_crops and ocr_debug_path:
                save_ocr_crop(frame, ocr_debug_path.parent, t, native_idx)

        if parsed_scoreboards == 0:
            warnings.append("scoreboard_never_parsed")
        if confirmed_changes == 0:
            warnings.append("no_scoreboard_changes_confirmed")

        # ROI calibration: extract representative frames and run OCR on them
        ocr_summary = {
            "backend": self.scoreboard_reader.ocr.name,
            "backend_binary": self.scoreboard_reader.ocr.binary_path,
            "backend_available": self.scoreboard_reader.ocr.is_available,
            "total_reads": len(contexts),
            "parsed_successfully": parsed_scoreboards,
            "confirmed_changes": confirmed_changes,
            "roi": list(self.scoreboard_reader.roi),
        }

        debug_dir = paths.get("debug_dir")
        if debug_dir and self.cfg.save_ocr_debug:
            # Get Tesseract version if available
            tess_version = ""
            if hasattr(self.scoreboard_reader.ocr, "get_version_string"):
                try:
                    tess_version = self.scoreboard_reader.ocr.get_version_string()
                except Exception:
                    pass

            runtime_report_path = debug_dir / "runtime_diagnostic_report.json"
            if not runtime_report_path.exists():
                write_runtime_diagnostic_report(
                    debug_dir,
                    extra={
                        "backend_name": ocr_summary["backend"],
                        "backend_available": ocr_summary["backend_available"],
                        "binary_path": ocr_summary["backend_binary"],
                        "execution_mode": "os.system",
                        "tesseract_version": tess_version,
                        "roi_calibrated": self.cfg.scoreboard_roi is not None,
                        "roi": ocr_summary["roi"],
                        "known_issues": [
                            "Python 3.14 subprocess hangs on image/video ops — using os.system workaround",
                            "python -c multiline hangs on this system — must run from .py files",
                        ] if sys.version_info >= (3, 14) else [],
                    },
                )

            # Write OCR validation report
            write_ocr_validation_report(
                debug_dir,
                backend_name=ocr_summary["backend"],
                backend_binary_path=ocr_summary["backend_binary"],
                backend_available=ocr_summary["backend_available"],
                roi=ocr_summary["roi"],
                total_reads=ocr_summary["total_reads"],
                parsed_successfully=ocr_summary["parsed_successfully"],
                confirmed_changes=ocr_summary["confirmed_changes"],
                sample_records=[],  # populated from debug file if needed
                all_warnings=warnings,
            )

            # ROI calibration: if an explicit-file intake run already created
            # a calibration report, keep it. Otherwise generate one here.
            calib_report_path = debug_dir / "roi_calibration_report.json"
            if not calib_report_path.exists():
                try:
                    calibrate_from_video(
                        video_path,
                        roi=self.scoreboard_reader.roi,
                        ocr_engine=self.scoreboard_reader.ocr,
                        debug_dir=debug_dir,
                        num_frames=self.cfg.ocr_validation_frames,
                        timestamps=self.cfg.validation_timestamps,
                        preprocessing_config={
                            "upscale_factor": self.cfg.ocr_upscale_factor,
                            "blur_ksize": self.cfg.ocr_blur_ksize,
                            "use_adaptive_threshold": self.cfg.ocr_use_adaptive_threshold,
                            "adaptive_block_size": self.cfg.ocr_adaptive_block_size,
                            "adaptive_c": self.cfg.ocr_adaptive_c,
                        },
                    )
                except Exception as exc:
                    warnings.append(f"roi_calibration_failed:{type(exc).__name__}")

        # Event scoring
        events = self.event_scorer.run(contexts)
        highlight_recovery_candidates, highlight_recovery_audit = self.highlight_recovery_scorer.analyze_video(video_path)
        ranked_highlight_review = self.highlight_review_ranker.rank(highlight_recovery_candidates)

        if debug_dir and self.cfg.save_debug_json:
            write_json(debug_dir / "highlight_recovery_audit.json", highlight_recovery_audit)
            write_json(
                debug_dir / "highlight_recovery_candidates.json",
                [
                    {
                        "event_type": event.event_type,
                        "t_start": event.t_start,
                        "t_peak": event.t_peak,
                        "t_end": event.t_end,
                        "score": event.score,
                        "reasons": event.reasons,
                        "evidence": event.evidence,
                        "warnings": event.warnings,
                    }
                    for event in highlight_recovery_candidates
                ],
            )
            write_json(
                debug_dir / "highlight_review_ranked_candidates.json",
                ranked_highlight_review,
            )

        # Export clips
        exports = []
        for idx, event in enumerate(events[:self.cfg.target_shorts]):
            out_mp4 = paths["clips_dir"] / f"clip_{idx:02d}_{event.event_type}.mp4"
            out_json = paths["clips_dir"] / f"clip_{idx:02d}_{event.event_type}.json"
            export_clip(video_path, str(out_mp4), event.t_start, min(duration, event.t_end))

            payload = {
                "event_type": event.event_type,
                "score": event.score,
                "reasons": event.reasons,
                "t_start": round(event.t_start, 3),
                "t_peak": round(event.t_peak, 3),
                "t_end": round(min(duration, event.t_end), 3),
                "scoreboard_before": event.evidence.get("scoreboard_before"),
                "scoreboard_after": event.evidence.get("scoreboard_after"),
                "replay_signal": {
                    "detected": "replay_detected" in event.reasons,
                    "hits": event.evidence.get("replay_hits", 0),
                    "template": event.evidence.get("replay_template"),
                },
                "audio_support": {
                    "detected": "crowd_audio_spike" in event.reasons,
                    "zscore_peak": event.evidence.get("audio_zscore_peak"),
                },
                "warnings": event.warnings,
            }
            write_sidecar(str(out_json), payload)
            exports.append(
                {
                    "clip_path": str(out_mp4).replace("\\", "/"),
                    "meta_path": str(out_json).replace("\\", "/"),
                    "event_type": event.event_type,
                    "score": event.score,
                    "reasons": event.reasons,
                }
            )

        result = {
            "job_id": job_id,
            "status": "completed",
            "num_clips": len(exports),
            "clips": exports,
            "warnings": sorted(set(warnings)),
            "generated_at": utc_timestamp(),
            "video_meta": {
                "duration": round(duration, 3),
                "fps": round(fps, 3),
                "frame_width": frame_w,
                "frame_height": frame_h,
            },
            "ocr_summary": ocr_summary,
            "highlight_recovery_candidates": [
                {
                    "event_type": event.event_type,
                    "t_start": event.t_start,
                    "t_peak": event.t_peak,
                    "t_end": event.t_end,
                    "score": event.score,
                    "reasons": event.reasons,
                    "evidence": event.evidence,
                    "warnings": event.warnings,
                }
                for event in highlight_recovery_candidates
            ],
            "manual_review_candidates": ranked_highlight_review["top_candidates"],
        }
        write_manifest(paths["manifest_path"], result)
        write_manifest(paths["result_path"], result)
        return {
            "job_id": job_id,
            "status": result["status"],
            "num_clips": result["num_clips"],
            "clips": discover_job_clips(paths["job_dir"], job_id),
            "warnings": result["warnings"],
            "ocr_summary": ocr_summary,
            "highlight_recovery_candidates": result["highlight_recovery_candidates"],
            "manual_review_candidates": result["manual_review_candidates"],
        }


def run_football_job(
    video_path: str,
    job_id: str,
    *,
    cfg: Optional[PipelineConfig] = None,
    tracker=None,
    scoreboard_reader: Optional[ScoreboardReader] = None,
    replay_detector=None,
) -> dict:
    pipeline = FootballHighlightPipeline(
        cfg=cfg or PipelineConfig(),
        tracker=tracker,
        scoreboard_reader=scoreboard_reader,
        replay_detector=replay_detector,
    )
    return pipeline.run(video_path, job_id)


__all__ = [
    "FootballHighlightPipeline",
    "PipelineConfig",
    "run_football_job",
]
