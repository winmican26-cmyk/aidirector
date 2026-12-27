import cv2
import os
import json
from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import PipelineOrchestrator

cfg = PipelineConfig()
cfg.min_ocr_confidence = 0.5
cfg.min_parsed_score_confidence = 0.5

orch = PipelineOrchestrator(cfg, output_dir="debug_refine")

video_path = r"C:\Users\mican\Downloads\AFC Bournemouth vs Manchester United.mp4"
roi = (40, 60, 400, 120)

# 72:20 is roughly 228s
timestamps = [225.0, 226.0, 227.0, 228.0, 229.0]

print("Running Refined Search on Match 2...")
# We use the internal _run_scoreboard_precision logic or similar
cap = cv2.VideoCapture(video_path)
if not cap.isOpened():
    print("FAILED TO OPEN VIDEO")
    exit(1)

fps = cap.get(cv2.CAP_PROP_FPS) or 25.0

samples = []
for ts in timestamps:
    frame_idx = int(round(ts * fps))
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
    ok, frame = cap.read()
    if not ok:
        print(f"FAILED TO READ FRAME AT {ts}")
        continue
    
    state, debug = orch.scoreboard_reader.read(
        frame, ts, frame_index=frame_idx, segmentation_template="left_mid_right"
    )
    
    print(f"TS: {ts} -> Best: {state.home_score}-{state.away_score} (Conf: {state.confidence:.2f})")
    for variant in state.score_variants:
        if variant['selected']:
            print(f"  WINNER: [{variant['crop_id']}] [{variant['variant']}] -> {variant['score_text']} (Raw: {variant['raw_text']})")
    
    samples.append({
        "ts": ts,
        "score": f"{state.home_score}-{state.away_score}",
        "variants": state.score_variants
    })

cap.release()

with open("debug_refine_results.json", "w") as f:
    json.dump(samples, f, indent=2)

print("DONE. Results saved to debug_refine_results.json")
