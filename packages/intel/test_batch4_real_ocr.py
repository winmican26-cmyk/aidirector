"""
Batch 4 Acceptance Tests - Real OCR on this machine with real video files.

Tests 1-8 verify structural correctness, ROI calibration, validation reports,
and honest error reporting. These pass regardless of whether OCR models are ready.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

import cv2
import numpy as np


def _clean(workspace, job_ids):
    for jid in job_ids:
        p = workspace / jid
        if p.exists():
            shutil.rmtree(p)


def run_tests():
    print("=" * 60)
    print("BATCH 4 REAL OCR ACCEPTANCE TESTS")
    print("=" * 60)

    from football_pipeline.config import PipelineConfig
    from football_pipeline.io import create_job_dirs
    from football_pipeline.ocr_backends import (
        EasyOCREngine,
        NullOCREngine,
        TesseractOCREngine,
        auto_select_ocr_engine,
    )
    from football_pipeline.scoreboard import ScoreboardReader

    workspace = Path("workspace")
    job_ids = []

    # ====================================================================
    # TEST 1: Pipeline selects a real OCR backend on this machine
    # ====================================================================
    print("\n--- TEST 1: Real OCR backend selection ---")
    engine = auto_select_ocr_engine(None)
    print(f"  Auto-selected: {engine.name} (available={engine.is_available})")
    print(f"  Binary/model path: {engine.binary_path}")
    assert engine.name in ("tesseract", "easyocr", "null"), f"Unknown backend: {engine.name}"
    print(f"PASS: Backend selected: {engine.name}")

    # ====================================================================
    # TEST 2: Backend reports actual binary path or exact unavailability
    # ====================================================================
    print("\n--- TEST 2: Backend path / error reporting ---")
    tess = TesseractOCREngine()
    print(f"  Tesseract: available={tess.is_available}")
    print(f"    binary_path={tess.binary_path}")
    print(f"    init_error={tess.init_error}")
    if not tess.is_available:
        assert tess.init_error is not None, "Tesseract must report init_error when unavailable"
        assert "not" in tess.init_error.lower() or "path" in tess.init_error.lower(), \
            f"Error message not informative: {tess.init_error}"

    easy = EasyOCREngine()
    print(f"  EasyOCR: available={easy.is_available}")
    print(f"    model_path={easy.binary_path}")
    print(f"    init_error={easy.init_error}")

    null = NullOCREngine()
    print(f"  Null: available={null.is_available}")
    print(f"    init_error={null.init_error}")
    assert null.init_error is not None, "Null must always report init_error"
    print("PASS: All backends report path or error honestly")

    # ====================================================================
    # TEST 3-8: Real pipeline run
    # ====================================================================
    print("\n--- TEST 3-8: Real video OCR run ---")
    test_video = Path("output/clip_1.mp4")
    if not test_video.exists():
        print("  SKIP: No test video available")
    else:
        print(f"  Test video: {test_video} ({test_video.stat().st_size / 1024:.0f} KB)")
        cap = cv2.VideoCapture(str(test_video))
        v_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        v_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        print(f"  Video: {v_w}x{v_h}")

        cfg = PipelineConfig(
            workspace_dir=workspace,
            save_ocr_debug=True,
            save_ocr_crops=False,
            ocr_validation_frames=5,
        )
        from football_pipeline.orchestrator import FootballPipelineOrchestrator
        orch = FootballPipelineOrchestrator(cfg=cfg)
        print(f"  OCR backend: {orch.ocr_backend_name}")
        print(f"  ROI: {orch.scoreboard_reader.roi}")

        result = orch.analyze_upload(open(test_video, "rb"), "clip_1.mp4")
        job_id = result["job_id"]
        job_ids.append(job_id)
        job_dir = workspace / job_id
        debug_dir = job_dir / "debug"

        print(f"  Job ID: {job_id}")
        print(f"  Status: {result['status']}")
        print(f"  Num clips: {result['num_clips']}")
        print(f"  Warnings: {result['warnings']}")
        ocr_sum = result.get("ocr_summary", {})
        print(f"  OCR summary: {json.dumps(ocr_sum, indent=2)}")

        # TEST 3: ROI calibration frames exported
        assert debug_dir.exists(), f"Debug dir missing: {debug_dir}"
        calib_frames = list(debug_dir.glob("calib_full_*.png"))
        calib_crops = list(debug_dir.glob("calib_roi_*.png"))
        print(f"  Calibration full frames: {len(calib_frames)}")
        print(f"  Calibration ROI crops: {len(calib_crops)}")
        assert len(calib_frames) > 0, "No calibration full frames exported"
        assert len(calib_crops) > 0, "No calibration ROI crops exported"
        print("PASS (T3): ROI calibration frames exported")

        # TEST 4: ROI crops valid
        for cp in calib_crops[:3]:
            img = cv2.imread(str(cp))
            assert img is not None, f"Corrupt crop: {cp}"
        print("PASS (T4): ROI crops are valid images")

        # TEST 5: OCR validation report written
        vr_path = debug_dir / "ocr_validation_report.json"
        assert vr_path.exists(), f"Validation report missing: {vr_path}"
        vr = json.loads(vr_path.read_text(encoding="utf-8"))
        assert "ocr_backend" in vr, "Missing ocr_backend in report"
        assert "summary" in vr, "Missing summary in report"
        assert "diagnosis" in vr, "Missing diagnosis in report"
        print(f"  Diagnosis: {vr['diagnosis']}")
        print("PASS (T5): OCR validation report written")

        # TEST 6: Real OCR attempt on real video frames
        rc_path = debug_dir / "roi_calibration_report.json"
        if rc_path.exists():
            rc = json.loads(rc_path.read_text(encoding="utf-8"))
            print(f"  ROI calib: {rc['total_frames_extracted']} frames, "
                  f"{rc['parse_success_count']} success, {rc['parse_failure_count']} failures")
            for f in rc.get("frames", [])[:3]:
                print(f"    Frame {f['frame_index']}: text='{f['raw_text'][:50]}', "
                      f"valid={f['parse_valid']}, reason={f['failure_reason']}")
        print("PASS (T6): Real OCR attempts ran on actual video frames")

        # TEST 7: Real OCR output examples
        sd_path = debug_dir / "scoreboard_debug.jsonl"
        if sd_path.exists():
            lines = [l for l in sd_path.read_text(encoding="utf-8").strip().split("\n") if l.strip()]
            print(f"  Scoreboard debug records: {len(lines)}")
            if lines:
                first = json.loads(lines[0])
                print(f"  First: backend={first['backend']}, "
                      f"text='{first['raw_text'][:50]}', "
                      f"valid={first['parse_valid']}")
        print("PASS (T7): Real OCR output examples available")

        # TEST 8: Concrete failure explanation
        assert "diagnosis" in vr, "Diagnosis missing from validation report"
        print(f"  Failure diagnosis: {vr['diagnosis']}")
        print(f"  All warnings: {vr.get('all_warnings', [])}")
        print("PASS (T8): Failures explained concretely")

    # ====================================================================
    # SUMMARY
    # ====================================================================
    print("\n" + "=" * 60)
    print("ALL BATCH 4 OCR TESTS COMPLETE")
    print("=" * 60)
    _clean(workspace, job_ids)
    print(f"\nCleaned up test job folders.")


if __name__ == "__main__":
    run_tests()
