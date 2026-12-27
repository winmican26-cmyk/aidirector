import sys
from pathlib import Path
from typing import Tuple

# Add the project root to the path
sys.path.append(str(Path(__file__).parent))

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator
import json

def test_batch11_segmentation():
    """
    Test scorebug segmentation on Sporting.mp4.
    """
    input_file = "input/Sporting.mp4"
    if not Path(input_file).exists():
        print(f"Skipping test: {input_file} not found.")
        return

    # ROI for Sporting.mp4 from Batch 10
    # Refined ROI: [892, 45, 1238, 107] (x1, y1, x2, y2)
    # Actually, we should use the one suggested in Batch 11 request if any,
    # or the one from the orchestrator's default/candidates.
    # The request says "Keep the Batch 10 refined ROI as the base".
    
    cfg = PipelineConfig(
        explicit_input_path=input_file,
        validation_mode="segmentation",
        scoreboard_roi=(30, 40, 410, 85),
        ocr_sample_count=10,
        stability_step_sec=5.0,
        stability_window_start_sec=90.0,
        stability_window_end_sec=150.0,
        save_debug_json=True,
    )

    orch = FootballPipelineOrchestrator(cfg=cfg)
    print(f"Running segmentation evaluation on {input_file}...")
    result = orch.analyze_configured_input()

    job_id = result.get("job_id")
    if not job_id or job_id == "intake_rejected":
        print(f"Intake rejected: {result.get('warnings')}")
        return

    debug_dir = Path("workspace") / job_id / "debug"
    report_path = debug_dir / "scorebug_segmentation_report.json"

    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        print("\n--- Scorebug Segmentation Report ---")
        print(f"File: {report['file_used']}")
        print(f"Best Template: {report.get('best_template_selected')}")
        print(f"Baseline Success Rate: {report.get('baseline_parse_success_rate')}")
        print(f"Best Success Rate: {report.get('best_parse_success_rate')}")
        print(f"Improved: {report.get('segmentation_improved')}")
        
        print("\nTemplates Tested:")
        for t in report.get("templates_tested", []):
            print(f"  - {t['template_name']}: {t['parse_success_rate']:.4f} success, {t['nonsense_state_count']} nonsense states")

        # Required Artifacts Check
        required = [
            "asset_intake_report.json",
            "input_validation_report.json",
            "runtime_diagnostic_report.json",
            "ocr_validation_report.json",
            "roi_calibration_report.json",
            "scoreboard_stability_report.json",
            "scoreboard_precision_report.json",
            "scorebug_segmentation_report.json"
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
    test_batch11_segmentation()
