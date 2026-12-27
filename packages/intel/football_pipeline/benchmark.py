from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

from .config import PipelineConfig
from .io import write_benchmark_summary_csv, write_benchmark_summary_json, write_score_change_report
from .scoreboard import OCRScoreSample, build_score_change_report, evaluate_score_changes


@dataclass
class ExpectedScoreChange:
    previous_score: str
    new_score: str
    expected_detected_at: float


@dataclass
class BenchmarkCase:
    video_path: str
    ocr_samples: List[OCRScoreSample]
    expected_changes: List[ExpectedScoreChange]
    roi: Optional[List[int]] = None
    segmentation_template: Optional[str] = None


@dataclass
class BenchmarkResult:
    video_path: str
    expected_count: int
    detected_count: int
    matched_count: int
    false_positive_count: int
    miss_count: int
    precision: float
    recall: float
    avg_detection_lag_seconds: float
    avg_confidence_score: float
    auto_accept_count: int
    review_count: int
    reject_count: int
    strong_count: int
    medium_count: int
    weak_count: int
    report_path: str


def run_benchmark_suite(
    cases: List[BenchmarkCase],
    config: PipelineConfig,
    output_dir: Path,
) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    
    for idx, case in enumerate(cases):
        tracking_result = evaluate_score_changes(case.ocr_samples, config)
        report = build_score_change_report(
            tracking_result,
            case.video_path,
            case.roi,
            case.segmentation_template
        )
        
        report_filename = f"benchmark_report_{idx:03d}_{Path(case.video_path).stem}.json"
        report_path = output_dir / report_filename
        write_score_change_report(report_path, report)
        
        # Matching logic
        matched_indices = set()
        lags = []
        conf_scores = []
        
        detected_changes = result_changes = tracking_result.confirmed_score_changes
        
        for expected in case.expected_changes:
            best_match_idx = -1
            best_lag = float('inf')
            
            for d_idx, detected in enumerate(detected_changes):
                if d_idx in matched_indices:
                    continue
                
                # Check score match
                if (detected.previous_score == expected.previous_score and 
                    detected.new_score == expected.new_score):
                    
                    lag = detected.detected_at - expected.expected_detected_at
                    if abs(lag) <= config.expected_match_tolerance_seconds:
                        if abs(lag) < best_lag:
                            best_lag = lag
                            best_match_idx = d_idx
            
            if best_match_idx != -1:
                matched_indices.add(best_match_idx)
                lags.append(best_lag)
                conf_scores.append(detected_changes[best_match_idx].confidence_score)

        matched_count = len(matched_indices)
        detected_count = len(detected_changes)
        expected_count = len(case.expected_changes)
        
        fp_count = detected_count - matched_count
        miss_count = expected_count - matched_count
        
        precision = matched_count / detected_count if detected_count > 0 else 1.0
        recall = matched_count / expected_count if expected_count > 0 else 1.0
        avg_lag = sum(lags) / len(lags) if lags else 0.0
        avg_conf = sum(conf_scores) / len(conf_scores) if conf_scores else 0.0
        
        auto_count = sum(1 for c in detected_changes if c.confidence_bucket == "auto_accept")
        review_count = sum(1 for c in detected_changes if c.confidence_bucket == "review")
        reject_count = sum(1 for c in detected_changes if c.confidence_bucket == "reject")
        
        strong_count = sum(1 for c in detected_changes if getattr(c, 'transition_type', 'strong') == 'strong')
        medium_count = sum(1 for c in detected_changes if getattr(c, 'transition_type', '') == 'medium')
        weak_count = sum(1 for c in detected_changes if getattr(c, 'transition_type', '') == 'weak')

        results.append(BenchmarkResult(
            video_path=case.video_path,
            expected_count=expected_count,
            detected_count=detected_count,
            matched_count=matched_count,
            false_positive_count=fp_count,
            miss_count=miss_count,
            precision=round(precision, 4),
            recall=round(recall, 4),
            avg_detection_lag_seconds=round(avg_lag, 2),
            avg_confidence_score=round(avg_conf, 4),
            auto_accept_count=auto_count,
            review_count=review_count,
            reject_count=reject_count,
            strong_count=strong_count,
            medium_count=medium_count,
            weak_count=weak_count,
            report_path=str(report_path)
        ))

    # Suite summary
    total_expected = sum(r.expected_count for r in results)
    total_detected = sum(r.detected_count for r in results)
    total_matched = sum(r.matched_count for r in results)
    
    suite_precision = total_matched / total_detected if total_detected > 0 else 1.0
    suite_recall = total_matched / total_expected if total_expected > 0 else 1.0
    
    summary = {
        "suite_totals": {
            "expected_count": total_expected,
            "detected_count": total_detected,
            "matched_count": total_matched,
            "false_positive_count": total_detected - total_matched,
            "miss_count": total_expected - total_matched,
            "precision": round(suite_precision, 4),
            "recall": round(suite_recall, 4),
            "strong_count_total": sum(r.strong_count for r in results),
            "medium_count_total": sum(r.medium_count for r in results),
            "weak_count_total": sum(r.weak_count for r in results),
        },
        "individual_results": [as_dict(r) for r in results]
    }
    
    json_path = output_dir / "benchmark_summary.json"
    csv_path = output_dir / "benchmark_summary.csv"
    
    write_benchmark_summary_json(json_path, summary)
    write_benchmark_summary_csv(csv_path, [as_dict(r) for r in results])
    
    return {
        "suite_summary": summary,
        "summary_json_path": str(json_path),
        "summary_csv_path": str(csv_path)
    }

def as_dict(obj: Any) -> dict:
    from dataclasses import asdict
    return asdict(obj)
