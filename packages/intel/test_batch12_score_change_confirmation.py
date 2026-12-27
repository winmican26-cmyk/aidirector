import sys
from pathlib import Path
from typing import Tuple

# Add the project root to the path
sys.path.append(str(Path(__file__).parent))

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator
import json

def test_batch12_score_change():
    """
    Test score change confirmation on Sporting.mp4.
    """
    input_file = "input/Sporting.mp4"
    if not Path(input_file).exists():
        print(f"Skipping test: {input_file} not found.")
        return

    # ROI for Sporting.mp4 (720p top-left)
    # Refined ROI from Batch 11
    
    cfg = PipelineConfig(
        explicit_input_path=input_file,
        validation_mode="score_change",
        scoreboard_roi=(38, 40, 418, 85),
        ocr_sample_count=10,
        stability_step_sec=5.0,
        # Match play window for Sporting.mp4
        stability_window_start_sec=90.0,
        stability_window_end_sec=140.0, 
        save_debug_json=True,
        # Batch 12 specific
        score_confirmation_count=2,
        change_confirmation_count=1,
    )

    orch = FootballPipelineOrchestrator(cfg=cfg)
    print(f"Running score-change evaluation on {input_file}...")
    result = orch.analyze_configured_input()

    job_id = result.get("job_id")
    if not job_id or job_id == "intake_rejected":
        print(f"Intake rejected: {result.get('warnings')}")
        return

    debug_dir = Path("workspace") / job_id / "debug"
    report_path = debug_dir / "score_change_report.json"

    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        print("\n--- Score Change Confirmation Report ---")
        print(f"File: {report['file_used']}")
        print(f"Template Used: {report.get('segmentation_template')}")
        print(f"Configs: {report.get('config_used')}")
        
        stable_states = report.get("confirmed_stable_states", [])
        print(f"\nConfirmed Stable States: {len(stable_states)}")
        for s in stable_states:
            print(f"  {s['t_start']:.1f}s - {s['t_end']:.1f}s: {s['state']}")

        rejected = report.get("rejected_flicker_states", [])
        print(f"Rejected Flicker States: {len(rejected)}")
        for r in rejected:
             print(f"  {r.get('t_start', r.get('t')):.1f}s: {r['state']} (reads={r.get('reads', r.get('count'))})")

        confirmed_changes = report.get("confirmed_score_changes", [])
        print(f"\nConfirmed Score Changes: {len(confirmed_changes)}")
        for c in confirmed_changes:
            pre = c.get('pre_stable_duration', 'N/A')
            post = c.get('post_stable_duration', 'N/A')
            print(f"  CHANGE DETECTED: {c['before']} -> {c['after']} at {c['t_detected']:.1f}s (PreStable: {pre}s, PostStable: {post}s)")

        if not confirmed_changes:
            print(f"\nBLOCKER: {report.get('blocker')}")

        # Required Artifacts Check
        required = [
            "asset_intake_report.json",
            "input_validation_report.json",
            "runtime_diagnostic_report.json",
            "ocr_validation_report.json",
            "roi_calibration_report.json",
            "scoreboard_stability_report.json",
            "scoreboard_precision_report.json",
            "scorebug_segmentation_report.json",
            "score_change_report.json"
        ]
        print("\nArtifact Check:")
        for req in required:
            p = debug_dir / req
            status = "FOUND" if p.exists() else "MISSING"
            print(f"  {req}: {status}")

    else:
        print(f"ERROR: Report not found at {report_path}")
        print(f"Result warnings: {result.get('warnings')}")

if __name__ == "__main__":
    test_batch12_score_change()
