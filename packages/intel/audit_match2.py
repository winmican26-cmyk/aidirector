import cv2
import json
from football_pipeline.scoreboard import ScoreboardReader
from football_pipeline.ocr_backends import EasyOCREngine

# --- SETTINGS ---
VIDEO_PATH = "C:/Users/mican/Downloads/AFC Bournemouth vs Manchester United.mp4"
ROI = (40, 60, 400, 120)
TEMPLATE = "left_mid_right"
TIMESTAMPS = [205.0, 207.0, 209.0, 211.0, 213.0, 214.0, 215.0, 216.0, 217.0, 218.0, 219.0, 220.0, 221.0, 223.0, 225.0]

def audit_match2():
    engine = EasyOCREngine()
    reader = ScoreboardReader(engine, ROI)
    cap = cv2.VideoCapture(VIDEO_PATH)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    
    audit = []
    for t in TIMESTAMPS:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, frame = cap.read()
        if not ok: continue
        
        state, debug = reader.read(frame, t, segmentation_template=TEMPLATE)
        winning_crop = None
        candidate_states = []
        for variant in debug.score_variants:
            if variant.get("selected"):
                winning_crop = {
                    "crop_id": variant.get("crop_id"),
                    "variant": variant.get("variant"),
                    "bounding_box": variant.get("bounding_box") or variant.get("box"),
                    "easyocr_raw_text": variant.get("easyocr_raw_text"),
                    "tesseract_raw_text": variant.get("tesseract_raw_text"),
                    "digit_recognizer_output": variant.get("digit_recognizer_output"),
                    "selected_backend": variant.get("selected_backend"),
                    "ocr_raw_text": variant.get("ocr_raw_text") or variant.get("raw_text"),
                    "parsed_score": variant.get("parsed_score") or variant.get("score_text"),
                    "rejection_reason": variant.get("rejection_reason"),
                }
            parsed_score = variant.get("parsed_score") or variant.get("score_text")
            if parsed_score and parsed_score not in candidate_states:
                candidate_states.append(parsed_score)

        audit.append({
            "timestamp": t,
            "raw": state.raw_text,
            "score": f"{state.home_score}-{state.away_score}" if state.home_score is not None else None,
            "confidence": state.confidence,
            "read_type": state.read_type,
            "candidate_states": candidate_states,
            "winning_crop": winning_crop,
            "crop_candidates": debug.score_variants,
        })
        print(
            f"T={t} | detected={audit[-1]['score']} | "
            f"candidates={candidate_states} | winner={winning_crop}"
        )

    with open("match2_audit.json", "w") as f:
        json.dump(audit, f, indent=2)

if __name__ == "__main__":
    audit_match2()
