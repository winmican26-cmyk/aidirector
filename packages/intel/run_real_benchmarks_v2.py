import cv2
import os
import json
from pathlib import Path
from football_pipeline.config import PipelineConfig
from football_pipeline.scoreboard import ScoreboardReader, OCRScoreSample
from football_pipeline.ocr_backends import EasyOCREngine
from football_pipeline.benchmark import BenchmarkCase, ExpectedScoreChange
from football_pipeline.orchestrator import PipelineOrchestrator

# Configuration
cfg = PipelineConfig(
    score_confirmation_count=2, # slightly more aggressive for jump cuts
    min_stable_duration=1.0,
    max_null_gap_seconds=10.0, # large gap for highlights where scoreboard disappears
    sampling_interval_seconds=1.0,
    auto_accept_confidence=0.85,
    review_confidence=0.65,
    expected_match_tolerance_seconds=12.0
)

# Backend
engine = EasyOCREngine()

# Video sections for benchmarking (focused on transition zones)
matches = [
    {
        "name": "SPORTING",
        "path": r"c:\Users\mican\Documents\OmegaClips\input\Sporting.mp4",
        "roi": [38, 40, 418, 85],
        "template": "left_mid_right",
        "start": 120, "end": 160,
        "expected": [ExpectedScoreChange("0-0", "1-0", 136.0)]
    },
    {
        "name": "BOU_MUN",
        "path": r"C:\Users\mican\Downloads\AFC Bournemouth vs Manchester United.mp4",
        "roi": [40, 60, 400, 120],
        "template": "left_mid_right",
        "start": 120, "end": 300, # Jumping from 0-0 at 58' to 2-2 at 100' in broadcast
        "expected": [
            ExpectedScoreChange("0-0", "2-2", 215.0) # Estimated jump in highlight cut
        ]
    },
    {
         "name": "EVE_CHE",
         "path": r"C:\Users\mican\Downloads\Everton_v_Chelsea_PRE.mp4",
         "roi": [35, 60, 380, 115],
         "template": "left_mid_right",
         "start": 10, "end": 50,
         "expected": []
    },
    {
        "name": "ARS_LEV",
        "path": r"C:\Users\mican\Downloads\Arsenal_vs_Bayer_Leverkusen__Ext.mp4",
        "roi": [35, 50, 400, 110],
        "template": "left_mid_right", 
        "start": 120, "end": 140,
        "expected": []
    },
    {
        "name": "REAL_CITY",
        "path": r"C:\Users\mican\Downloads\real_city.mp4",
        "roi": [10, 10, 400, 100],
        "template": "left_mid_right",
        "start": 0, "end": 30,
        "expected": []
    }
]

cases = []

for m in matches:
    if not os.path.exists(m['path']):
        print(f"Skipping {m['name']} - path not found")
        continue

    print(f"Processing {m['name']}...")
    cap = cv2.VideoCapture(m['path'])
    reader = ScoreboardReader(engine, m['roi'])
    samples = []
    
    for t in range(m['start'], m['end'] + 1):
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ret, frame = cap.read()
        if not ret: break
        
        state, debug = reader.read(frame, float(t), segmentation_template=m['template'])
        samples.append(OCRScoreSample(
            timestamp=float(t),
            score_text=f"{state.home_score}-{state.away_score}" if state.home_score is not None and state.away_score is not None else None,
            clock_text=state.clock_text,
            score_confidence=debug.score_confidence if hasattr(debug, 'score_confidence') else 0.8
        ))
    cap.release()
    
    cases.append(BenchmarkCase(
        video_path=m['path'],
        ocr_samples=samples,
        expected_changes=m['expected'],
        roi=m['roi'],
        segmentation_template=m['template']
    ))

orchestrator = PipelineOrchestrator(cfg, output_dir="artifacts/real_bench_final")
result = orchestrator.run_score_change_benchmark(cases)

print("BENCHMARK_COMPLETE")
print(f"Summary JSON path: {result['summary_json_path']}")
