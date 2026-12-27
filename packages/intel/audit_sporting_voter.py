from __future__ import annotations

import cv2
import json
from pathlib import Path
from football_pipeline.scoreboard import ScoreboardReader
from football_pipeline.ocr_backends import auto_select_ocr_engine

# --- SETTINGS ---
VIDEO_PATH = "c:/Users/mican/Documents/OmegaClips/input/Sporting.mp4"
ROI = (38, 40, 418, 85)
TEMPLATE = "score_only" # Provides the full score-region to the voter
# Sporting goal happens around 142s. 
# Pre-goal window roughly 110s to 140s.
AUDIT_TIMESTAMPS = [115.0, 118.0, 120.0, 122.0, 125.0, 128.0, 130.0, 132.0, 135.0, 138.0]


def run_voter_audit():
    engine = auto_select_ocr_engine()
    reader = ScoreboardReader(engine, ROI)
    
    audit_results = []
    
    cap = cv2.VideoCapture(VIDEO_PATH)
    if not cap.isOpened():
        print(f"Failed to open {VIDEO_PATH}")
        return

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    
    print(f"--- Sporting Pre-Goal Audit (Multi-Variant OCR) ---")
    
    for t in AUDIT_TIMESTAMPS:
        frame_idx = int(round(t * fps))
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ok, frame = cap.read()
        if not ok:
            print(f"Failed to read frame at {t}s")
            continue
            
        state, debug = reader.read(frame, t, segmentation_template=TEMPLATE)
        
        audit_results.append({
            "timestamp": t,
            "selected_score": state.home_score if state.parse_valid else None,
            "read_type": state.read_type,
            "parser_confidence": state.parser_confidence,
            "variants": debug.score_variants
        })
        
        winner_score = f"{state.home_score}-{state.away_score}" if state.home_score is not None else "None"
        print(f"T={t:.1f}s | Winner: {winner_score} | Type: {state.read_type}")
        for v in debug.score_variants:
            v_score = v["score"] or "None"
            print(f"  - {v['name']:<20}: {v['text']:<15} -> {v_score}")

    cap.release()
    
    # Write to audit artifact
    artifact_path = Path("artifacts/sporting_pregoal_voter_audit.json")
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    with open(artifact_path, "w") as f:
        json.dump(audit_results, f, indent=2)
        
    print(f"\nAudit complete. Artifact written to: {artifact_path}")

if __name__ == "__main__":
    run_voter_audit()
