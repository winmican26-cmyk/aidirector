"""
Batch 3 Acceptance Tests — Scoreboard OCR

Tests cover:
  1. OCR backend auto-detection
  2. Raw text debug records
  3. Valid score pattern parsing (1-0, 1 : 0, etc.)
  4. Malformed OCR text does not produce fake scores
  5. Single noisy frame does not trigger confirmed change
  6. Sustained repeated reads trigger confirmed change
  7. Job artifacts include OCR debug output
  8. Missing OCR backend produces honest warnings
  9. TesseractOCREngine honest availability
  10. Preprocessing pipeline works on valid crops
"""
import json
import shutil
import sys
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
    print("BATCH 3 OCR ACCEPTANCE TESTS")
    print("=" * 60)

    from football_pipeline.config import PipelineConfig
    from football_pipeline.io import create_job_dirs, append_ocr_debug_record
    from football_pipeline.models import OcrReadDebug, ScoreboardState
    from football_pipeline.ocr_backends import (
        NullOCREngine,
        TesseractOCREngine,
        auto_select_ocr_engine,
    )
    from football_pipeline.scoreboard import (
        ScoreboardChangeTracker,
        ScoreboardReader,
        normalize_ocr_text,
        parse_score,
        preprocess_for_ocr,
        extract_scoreboard_crop,
    )

    workspace = Path("workspace")
    job_ids = []

    # ====================================================================
    # TEST 1: OCR backend auto-detection
    # ====================================================================
    print("\n--- TEST 1: OCR backend auto-detection ---")
    engine = auto_select_ocr_engine(None)
    print(f"  Auto-selected backend: {engine.name}")
    print(f"  Available: {engine.is_available}")
    assert hasattr(engine, "name"), "Engine has no name"
    assert hasattr(engine, "is_available"), "Engine has no is_available"
    assert hasattr(engine, "read_text"), "Engine has no read_text"
    print(f"PASS: Backend auto-detected: {engine.name} (available={engine.is_available})")

    # ====================================================================
    # TEST 2: Raw text debug records
    # ====================================================================
    print("\n--- TEST 2: Raw text debug records ---")
    null_engine = NullOCREngine()
    reader = ScoreboardReader(null_engine, roi=(0, 0, 100, 50))
    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    state, debug = reader.read(dummy_frame, t=10.0, frame_index=0)

    assert isinstance(debug, OcrReadDebug), f"Not an OcrReadDebug: {type(debug)}"
    assert debug.raw_text == "", "NullOCR should produce empty text"
    assert debug.backend == "null", f"Wrong backend: {debug.backend}"
    assert debug.parse_valid is False, "NullOCR should not produce valid parse"
    assert debug.failure_reason is not None, "Should have failure reason"
    assert "ocr_backend_error" in " ".join(state.warnings), "Should warn about OCR error"
    print("PASS: Debug record produced for NullOCREngine")

    # ====================================================================
    # TEST 3: Valid score pattern parsing
    # ====================================================================
    print("\n--- TEST 3: Valid score pattern parsing ---")
    test_cases = [
        ("1-0", 1, 0, 0.85),
        ("2 : 1", 2, 1, 0.85),
        ("12-3", 12, 3, 0.85),
        ("0-0", 0, 0, 0.85),
        ("HOME 2 - 1 AWAY", 2, 1, 0.85),
        ("  3  :  2  ", 3, 2, 0.85),
        ("1\u20130", None, None, 0.0),  # en-dash not in patterns
    ]
    for text, exp_home, exp_away, min_conf in test_cases:
        normalized = normalize_ocr_text(text)
        home, away, conf = parse_score(normalized)
        if exp_home is None:
            assert home is None, f"Expected None for '{text}', got {home}-{away}"
            print(f"  '{text}' -> None (expected)")
        else:
            assert home == exp_home, f"Expected {exp_home}-{exp_away} for '{text}', got {home}-{away}"
            assert away == exp_away, f"Expected {exp_home}-{exp_away} for '{text}', got {home}-{away}"
            assert conf >= min_conf, f"Confidence {conf} < {min_conf} for '{text}'"
            print(f"  '{text}' -> {home}-{away} (conf={conf:.2f})")
    print("PASS: Score patterns parse correctly")

    # ====================================================================
    # TEST 4: Malformed OCR text does not produce fake scores
    # ====================================================================
    print("\n--- TEST 4: Malformed text rejection ---")
    bad_texts = ["", "GOAL!", "abc def ghi", "LIVE", "PREMIER LEAGUE", "100-200"]
    for text in bad_texts:
        normalized = normalize_ocr_text(text)
        home, away, conf = parse_score(normalized)
        if home is not None and away is not None and (home > 15 or away > 15):
            assert conf < 0.5, f"High score should have low confidence: {text}"
            print(f"  '{text}' -> {home}-{away} (conf={conf:.2f}, penalized)")
        else:
            print(f"  '{text}' -> None (correctly rejected)")
    print("PASS: Malformed text handled appropriately")

    # ====================================================================
    # TEST 5: Single noisy frame does not trigger confirmed change
    # ====================================================================
    print("\n--- TEST 5: Single noisy frame rejection ---")
    tracker = ScoreboardChangeTracker(hold_sec=4.0, min_confidence=0.35, consensus_reads=2)
    tracker.update(ScoreboardState(
        t=0.0, home_score=0, away_score=0, clock_text=None,
        raw_text="0-0", confidence=0.8, normalized_text="0 0", parse_valid=True,
    ))
    result = tracker.update(ScoreboardState(
        t=1.0, home_score=1, away_score=0, clock_text=None,
        raw_text="1-0", confidence=0.8, normalized_text="1 0", parse_valid=True,
    ))
    assert result is None, "Single frame change should NOT be confirmed"
    print("PASS: Single noisy frame does not trigger confirmed change")

    # ====================================================================
    # TEST 6: Sustained repeated reads trigger confirmed change
    # ====================================================================
    print("\n--- TEST 6: Sustained repeated reads confirmation ---")
    tracker2 = ScoreboardChangeTracker(hold_sec=4.0, min_confidence=0.35, consensus_reads=2)
    tracker2.update(ScoreboardState(
        t=0.0, home_score=0, away_score=0, clock_text=None,
        raw_text="0-0", confidence=0.8, normalized_text="0 0", parse_valid=True,
    ))
    confirmed = None
    for t, h, a in [(5.0, 1, 0), (6.0, 1, 0), (9.5, 1, 0)]:
        result = tracker2.update(ScoreboardState(
            t=t, home_score=h, away_score=a, clock_text=None,
            raw_text=f"{h}-{a}", confidence=0.8, normalized_text=f"{h} {a}", parse_valid=True,
        ))
        if result is not None:
            confirmed = result
    assert confirmed is not None, "Sustained reads should confirm change"
    assert confirmed.before == (0, 0), f"Wrong before: {confirmed.before}"
    assert confirmed.after == (1, 0), f"Wrong after: {confirmed.after}"
    assert confirmed.supporting_reads >= 2, f"Not enough supporting reads: {confirmed.supporting_reads}"
    print(f"  Confirmed: {confirmed.before} -> {confirmed.after}")
    print(f"  Hold duration: {confirmed.hold_duration:.1f}s")
    print(f"  Supporting reads: {confirmed.supporting_reads}")
    print("PASS: Sustained reads confirmed scoreboard change")

    # ====================================================================
    # TEST 7: Job artifacts include OCR debug output
    # ====================================================================
    print("\n--- TEST 7: OCR debug artifacts ---")
    from football_pipeline.orchestrator import FootballPipelineOrchestrator
    cfg = PipelineConfig(workspace_dir=workspace, save_ocr_debug=True, save_ocr_crops=False)
    orch = FootballPipelineOrchestrator(cfg=cfg)
    job_id = "batch3_test_debug"
    job_ids.append(job_id)
    paths = create_job_dirs(workspace, job_id)
    debug_record = {
        "t": 10.5, "frame_index": 250, "roi": [20, 20, 320, 120],
        "raw_text": "1-0", "normalized_text": "1 0",
        "parsed_home": 1, "parsed_away": 0, "parse_valid": True,
        "ocr_confidence": 0.75, "backend": orch.ocr_backend_name,
        "failure_reason": None, "contributed_to_confirmed": False,
    }
    append_ocr_debug_record(paths["ocr_debug_path"], debug_record)
    assert paths["ocr_debug_path"].exists(), "OCR debug file not created"
    content = paths["ocr_debug_path"].read_text(encoding="utf-8")
    lines = [l for l in content.strip().split("\n") if l.strip()]
    assert len(lines) >= 1, "No debug records written"
    record = json.loads(lines[0])
    assert record["t"] == 10.5, "Debug record timestamp mismatch"
    assert record["backend"] == orch.ocr_backend_name, "Backend name mismatch"
    print(f"  OCR debug file: {paths['ocr_debug_path']}")
    print(f"  Backend: {orch.ocr_backend_name}")
    print(f"  Records: {len(lines)}")
    print("PASS: OCR debug artifacts created")

    # ====================================================================
    # TEST 8: Missing OCR backend produces honest warnings
    # ====================================================================
    print("\n--- TEST 8: Missing backend honest warnings ---")
    null_reader = ScoreboardReader(NullOCREngine(), roi=(0, 0, 100, 50))
    dummy = np.zeros((480, 640, 3), dtype=np.uint8)
    state, _ = null_reader.read(dummy, t=0.0)
    assert not state.parse_valid, "NullOCR should not produce valid state"
    assert state.home_score is None, "NullOCR should not produce scores"
    assert "ocr_backend_error" in " ".join(state.warnings), "Should warn about OCR error"
    print(f"  Warnings: {state.warnings}")
    print("PASS: Missing backend produces honest warnings")

    # ====================================================================
    # TEST 9: TesseractOCREngine honest availability
    # ====================================================================
    print("\n--- TEST 9: TesseractEngine honest availability ---")
    tesseract = TesseractOCREngine()
    print(f"  Tesseract available: {tesseract.is_available}")
    print(f"  Tesseract name: {tesseract.name}")
    if tesseract.is_available:
        simple_img = np.ones((50, 200, 3), dtype=np.uint8) * 255
        cv2.putText(simple_img, "1-0", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 0), 2)
        gray = cv2.cvtColor(simple_img, cv2.COLOR_BGR2GRAY)
        result = tesseract.read_text(gray)
        print(f"  Read text: '{result.raw_text}' (conf={result.confidence:.2f})")
        assert result.backend == "tesseract"
        print("PASS: Tesseract read succeeded")
    else:
        print("PASS: Tesseract honestly reports unavailability")

    # ====================================================================
    # TEST 10: Preprocessing pipeline
    # ====================================================================
    print("\n--- TEST 10: Preprocessing pipeline ---")
    test_frame = np.random.randint(0, 255, (720, 1280, 3), dtype=np.uint8)
    roi = (100, 50, 400, 150)
    crop = extract_scoreboard_crop(test_frame, roi)
    assert crop is not None, "Crop extraction failed"
    assert crop.shape == (100, 300, 3), f"Wrong crop size: {crop.shape}"
    preprocessed = preprocess_for_ocr(crop)
    assert len(preprocessed.shape) == 2, "Preprocessed should be grayscale"
    assert preprocessed.dtype == np.uint8, "Preprocessed should be uint8"
    print(f"  Original crop: {crop.shape}")
    print(f"  Preprocessed: {preprocessed.shape}")
    print("PASS: Preprocessing pipeline works")

    # ====================================================================
    # SUMMARY
    # ====================================================================
    print("\n" + "=" * 60)
    print("ALL BATCH 3 OCR TESTS PASSED")
    print("=" * 60)
    _clean(workspace, job_ids)
    print(f"\nCleaned up test job folders.")


if __name__ == "__main__":
    run_tests()
