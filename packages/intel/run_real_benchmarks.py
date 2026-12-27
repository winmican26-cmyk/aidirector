import cv2
import os
from pathlib import Path
from football_pipeline.config import PipelineConfig
from football_pipeline.scoreboard import ScoreboardReader, OCRScoreSample
from football_pipeline.ocr_backends import TesseractOCREngine
from football_pipeline.benchmark import BenchmarkCase, ExpectedScoreChange
from football_pipeline.orchestrator import PipelineOrchestrator

# Configuration
cfg = PipelineConfig(
    score_confirmation_count=3,
    min_stable_duration=2.0,
    max_null_gap_seconds=4.0,
    sampling_interval_seconds=1.0,
    auto_accept_confidence=0.85,
    review_confidence=0.65,
    expected_match_tolerance_seconds=10.0
)

# Backend
engine = TesseractOCREngine()

# Videos and ROIs
matches = [
    {
        "name": "Sporting",
        "path": r"c:\Users\mican\Documents\OmegaClips\input\Sporting.mp4",
        "roi": [38, 40, 418, 85],
        "template": "left_mid_right",
        "start": 100, "end": 200,
        "expected": [ExpectedScoreChange("0-0", "1-0", 135.0)]
    },
    {
        "name": "BOU_MUN",
        "path": r"C:\Users\mican\Downloads\AFC Bournemouth vs Manchester United.mp4",
        "roi": [40, 60, 400, 110],
        "template": "left_mid_right",
        "start": 110, "end": 310, # 0-0 skip to 1-2 jump cut likely
        "expected": [] # We'll see what it detects
    },
    {
         "name": "EVE_CHE",
         "path": r"C:\Users\mican\Downloads\Everton_v_Chelsea_PRE.mp4",
         "roi": [35, 60, 380, 115],
         "template": "left_mid_right",
         "start": 0, "end": 120,
         "expected": []
    },
    {
        "name": "ARS_LEV",
        "path": r"C:\Users\mican\Downloads\Arsenal_vs_Bayer_Leverkusen__Ext.mp4",
        "roi": [35, 50, 400, 110],
        "template": "left_mid_right", # Layout is different, we'll see if it parses
        "start": 115, "end": 140,
        "expected": []
    },
    {
        "name": "REAL_CITY",
        "path": r"C:\Users\mican\Downloads\real_city.mp4",
        "roi": [10, 10, 400, 100],
        "template": "left_mid_right",
        "start": 10, "end": 60,
        "expected": []
    }
]

cases = []

for m in matches:
    print(f"Processing {m['name']}...")
    cap = cv2.VideoCapture(m['path'])
    reader = ScoreboardReader(engine, m['roi'])
    samples = []
    
    for t in range(m['start'], m['end'] + 1):
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ret, frame = cap.read()
        if not ret: break
        
        state, _ = reader.read(frame, float(t), segmentation_template=m['template'])
        samples.append(OCRScoreSample(
            timestamp=float(t),
            score_text=f"{state.home_score}-{state.away_score}" if state.home_score is not None and state.away_score is not None else None,
            clock_text=state.clock_text,
            score_confidence=0.90 if state.parse_valid else 0.20 # Simple proxy for this run
        ))
    cap.release()
    
    cases.append(BenchmarkCase(
        video_path=m['path'],
        ocr_samples=samples,
        expected_changes=m['expected'],
        roi=m['roi'],
        segmentation_template=m['template']
    ))

orchestrator = PipelineOrchestrator(cfg, output_dir="artifacts/real_bench")
result = orchestrator.run_score_change_benchmark(cases)

print("BENCHMARK_COMPLETE")
print(f"Summary JSON at: {result['summary_json_path']}")
