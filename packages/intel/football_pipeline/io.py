import csv
import json
import os
import subprocess
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator, Iterable, List, Optional, Tuple

import cv2


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def create_job_dirs(workspace_dir: Path, job_id: str) -> dict[str, Path]:
    job_dir = workspace_dir / job_id
    uploads_dir = job_dir / "uploads"
    clips_dir = job_dir / "clips"
    debug_dir = job_dir / "debug"
    ensure_dir(workspace_dir)
    ensure_dir(job_dir)
    ensure_dir(uploads_dir)
    ensure_dir(clips_dir)
    ensure_dir(debug_dir)
    return {
        "job_dir": job_dir,
        "uploads_dir": uploads_dir,
        "clips_dir": clips_dir,
        "debug_dir": debug_dir,
        "manifest_path": job_dir / "manifest.json",
        "result_path": job_dir / "result.json",
        "ocr_debug_path": debug_dir / "scoreboard_debug.jsonl",
    }


def save_job_upload(upload_stream, destination: Path) -> Path:
    with destination.open("wb") as handle:
        while True:
            chunk = upload_stream.read(1024 * 1024)
            if not chunk:
                break
            handle.write(chunk)
    return destination


def write_manifest(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def write_asset_intake_report(debug_dir: Path, payload: dict) -> Path:
    report_path = debug_dir / "asset_intake_report.json"
    report_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return report_path


def write_scoreboard_stability_report(debug_dir: Path, payload: dict) -> Path:
    report_path = debug_dir / "scoreboard_stability_report.json"
    report_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return report_path


def write_scoreboard_precision_report(debug_dir: Path, payload: dict) -> Path:
    report_path = debug_dir / "scoreboard_precision_report.json"
    report_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return report_path


def write_scorebug_segmentation_report(debug_dir: Path, payload: dict) -> Path:
    report_path = debug_dir / "scorebug_segmentation_report.json"
    report_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return report_path


def _to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return {k: _to_jsonable(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(v) for v in value]
    return value


def write_json(path: str | Path, payload: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(_to_jsonable(payload), f, indent=2, ensure_ascii=False)


def write_truth_source_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_truth_stage_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_upload_stage_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_stage_contract_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_orchestrator_stage_trace(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_job_execution_trace(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_job_store_snapshot(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_csv(path: str | Path, rows: Iterable[dict[str, Any]], fieldnames: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = list(rows)

    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            safe_row = {k: row.get(k) for k in fieldnames}
            writer.writerow(safe_row)


def write_score_change_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_goal_candidate_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_goal_window_ranking_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_action_tightening_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_micro_localization_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_clip_product_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_reaction_refinement_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_replay_clustering_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_smart_crop_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_caption_render_report(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_render_manifest(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_delivery_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_match_render_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_cross_asset_validation_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_queue_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_packet_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_decision_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_trust_labeled_delivery_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_event_evidence_cards_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_non_goal_event_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_non_goal_render_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_non_goal_micro_localization_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_build_up_event_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_dribble_event_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_dribble_sequence_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_dribble_sequence_ranking_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_actor_track_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_actor_link_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_jersey_cue_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_roster_context_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_retrieval_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_query_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_discovery_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_label_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_label_query_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_profile_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_consolidation_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_cross_asset_candidate_query_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_cross_asset_candidate_profile_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_cross_asset_candidate_ranking_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_clip_selection_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_export_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_export_manifest(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_reel_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_reel_presentation_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_reel_ranking_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_candidate_reel_export_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_decision_audit_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_review_surface_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_actions_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def read_review_actions_summary(path: str | Path) -> dict[str, Any] | None:
    """Read existing review actions summary from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "all_review_actions" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def write_final_reviewed_candidate_reel_export_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_queue_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_session_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_session_history(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def read_review_session_history(path: str | Path) -> dict[str, Any] | None:
    """Read existing review session history from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "history_entries" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def write_review_session_rollback_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_action_log(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def read_review_action_log(path: str | Path) -> dict[str, Any] | None:
    """Read existing review action log from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "action_events" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def write_review_conflict_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_conflict_log(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_assignment_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_assignment_log(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def read_review_assignment_log(path: str | Path) -> dict[str, Any] | None:
    """Read existing review assignment log from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "assignment_events" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def write_reviewer_inbox_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def read_review_saved_filters(path: str | Path) -> dict[str, Any] | None:
    """Read existing saved filters from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "filters" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def write_review_saved_filters(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_annotations_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def read_review_annotations_summary(path: str | Path) -> dict[str, Any] | None:
    """Read existing review annotations summary from disk."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "annotation_records" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def write_review_evidence_cards_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_override_suggestions_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_smart_filters_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_queue_boosts_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_reviewer_workload_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_assignment_suggestions_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_conflict_surface_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_reviewer_performance_analytics_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_reviewer_decision_consistency_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_reviewer_pattern_insights_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_reviewer_fit_matrix_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_reviewer_recommendation_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_adaptive_review_routing_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_reviewer_action_recommendations_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_session_plans_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_session_plan_presets_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_plan_dry_run_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_plan_execution_guardrails_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_plan_execution_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_execution_console_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_execution_confirmation_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_execution_receipt_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_receipt_execution_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_execution_history_append(path: str | Path, record: dict[str, Any]) -> None:
    """Append one JSONL record to the execution history file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        import json
        f.write(json.dumps(_to_jsonable(record)) + "\n")


def write_review_execution_rollback_link_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_receipt_rollback_execution_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_execution_rollback_history_append(path: str | Path, record: dict[str, Any]) -> None:
    """Append one JSONL record to the rollback history file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        import json
        f.write(json.dumps(_to_jsonable(record)) + "\n")


def write_review_state_diff_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_review_outcome_tracking_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_audit_event_normalizer_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_unified_audit_timeline_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_dashboard_alerts_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_operator_dashboard_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ui_binding_contract_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ui_view_models_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ui_action_contract_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ui_action_payloads_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ui_action_responses_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_api_facade_routes_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_api_facade_handlers_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_api_facade_spec_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ball_tracking_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ball_event_context_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ball_aware_event_quality_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ball_aware_candidate_confidence_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_key_moment_detection_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_key_moment_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_attacking_phase_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_attacking_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_decisive_action_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_decisive_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_terminal_outcome_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_terminal_outcome_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_broadcast_payoff_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_broadcast_payoff_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_scoreboard_state_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_scoreboard_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_play_state_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_play_state_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ball_tracking_upgrade_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_ball_action_center_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_event_typing_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_event_type_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_highlight_packaging_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_highlight_packaging_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_smart_crop_framing_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_smart_crop_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_render_composition_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_render_composition_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_caption_generation_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_caption_intelligence_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_caption_generation_support_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_render_plan_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_export_readiness_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_export_manifest_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_render_execution_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_render_validation_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_render_output_registry_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_publishing_metadata_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_publish_readiness_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_delivery_bundle_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_youtube_publishing_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_publishing_queue_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_publishing_history_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_metadata_variants_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_distribution_planning_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_distribution_history_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_long_form_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def read_review_conflict_log(path: str | Path) -> dict[str, Any] | None:
    """Read existing review conflict log from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "conflict_events" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def write_final_candidate_reel_export_manifest(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_candidate_reel_export_index(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_event_quality_refinement_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_candidate_confidence_refinement_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_event_sequence_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_event_sequence_merge_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_sequence_ranking_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_export_selection_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_export_manifest(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_export_diversity_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_export_mix_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_export_priority_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_export_index(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_final_export_index_markdown(path: str | Path, content: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_final_export_mix_summary_markdown(path: str | Path, content: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_final_export_review_page(path: str | Path, content: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_non_goal_caption_render_summary(path: str | Path, report: dict[str, Any]) -> None:
    write_json(path, report)


def write_benchmark_summary_json(path: str | Path, summary: dict[str, Any]) -> None:
    write_json(path, summary)


def write_benchmark_summary_csv(path: str | Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = [
        "video_path",
        "expected_count",
        "detected_count",
        "matched_count",
        "false_positive_count",
        "miss_count",
        "precision",
        "recall",
        "avg_detection_lag_seconds",
        "avg_confidence_score",
        "auto_accept_count",
        "review_count",
        "reject_count",
        "report_path",
    ]
    write_csv(path, rows, fieldnames)


def discover_job_clips(job_dir: Path, job_id: str) -> list[dict]:
    clips_dir = job_dir / "clips"
    discovered = []
    for mp4_path in sorted(clips_dir.glob("*.mp4")):
        meta_path = mp4_path.with_suffix(".json")
        if not meta_path.exists():
            continue
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        clip_filename = mp4_path.name
        meta_filename = meta_path.name
        discovered.append(
            {
                "clip_path": f"/jobs/{job_id}/clips/{clip_filename}",
                "meta_path": f"/jobs/{job_id}/meta/{meta_filename}",
                "event_type": payload.get("event_type"),
                "score": payload.get("score"),
                "reasons": payload.get("reasons", []),
            }
        )
    return discovered


def safe_cleanup_job(job_dir: Path, workspace_dir: Path) -> None:
    resolved_job = job_dir.resolve()
    resolved_workspace = workspace_dir.resolve()
    if resolved_workspace not in resolved_job.parents:
        raise RuntimeError("Refusing to clean up outside workspace")
    if job_dir.exists():
        for child in job_dir.iterdir():
            if child.is_dir():
                safe_cleanup_job(child, workspace_dir)
            else:
                child.unlink()
        job_dir.rmdir()


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def probe_video(video_path: str) -> Tuple[float, float, int, int]:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()

    if frame_count <= 0 or fps <= 0:
        raise RuntimeError(f"Could not determine video properties: fps={fps}, frames={frame_count}")

    duration = frame_count / fps
    return duration, fps, width, height


def probe_video_profile(video_path: str | Path) -> dict[str, Any]:
    duration, fps, width, height = probe_video(str(video_path))
    return {
        "path": str(video_path),
        "width": width,
        "height": height,
        "fps": round(float(fps), 3),
        "duration_seconds": round(float(duration), 3),
        "aspect_ratio": round((float(width) / float(height)) if height else 0.0, 4),
        "is_portrait": bool(height > width),
        "is_strict_9_16": bool(width * 16 == height * 9) if width and height else False,
    }


def iter_sampled_frames(
    video_path: str,
    sample_fps: float,
    analysis_stride: int = 1,
) -> Generator[tuple[int, float, any], None, None]:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")

    native_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    sample_fps = max(0.25, float(sample_fps))
    sample_every = max(1, int(round(native_fps / sample_fps)))
    sample_every *= max(1, int(analysis_stride))

    frame_idx = -1
    while True:
        ok, frame = cap.read()
        if not ok or frame is None:
            break
        frame_idx += 1
        if frame_idx % sample_every != 0:
            continue
        yield frame_idx, frame_idx / native_fps, frame

    cap.release()


def extract_audio_wav(video_path: str, out_wav: Path, sr: int = 16000) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        video_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sr),
        str(out_wav),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return out_wav


def append_ocr_debug_record(path: Path, record: dict) -> None:
    """Append one JSONL line to the OCR debug log."""
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def write_runtime_diagnostic_report(debug_dir: Path, extra: dict) -> Path:
    """
    Write a runtime diagnostic report covering:
      - Python version and executable path
      - OCR backend name, binary path, availability
      - Execution mode (os.system, subprocess, etc.)
      - Tesseract version string
      - Known runtime issues
    """
    import sys

    report = {
        "python_version": sys.version,
        "python_executable": sys.executable,
        "platform": sys.platform,
        "ocr_backend": extra.get("backend_name", "unknown"),
        "ocr_backend_available": extra.get("backend_available", False),
        "ocr_binary_path": extra.get("binary_path"),
        "ocr_execution_mode": extra.get("execution_mode", "os.system"),
        "tesseract_version": extra.get("tesseract_version"),
        "roi_calibrated": extra.get("roi_calibrated", False),
        "roi_coordinates": extra.get("roi"),
        "known_issues": extra.get("known_issues", []),
        "generated_at": utc_timestamp(),
    }
    report_path = debug_dir / "runtime_diagnostic_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report_path


def save_ocr_crop(crop: "np.ndarray", debug_dir: Path, t: float, frame_index: int) -> Path:
    """Save a preprocessed scoreboard crop for later inspection."""
    import numpy as np
    safe_t = f"{t:.1f}".replace(".", "s")
    filename = f"ocr_crop_f{frame_index:06d}_t{safe_t}.png"
    out_path = debug_dir / filename
    cv2.imwrite(str(out_path), crop)
    return out_path


def write_ocr_validation_report(
    debug_dir: Path,
    *,
    backend_name: str,
    backend_binary_path: Optional[str],
    backend_available: bool,
    roi: list[int],
    total_reads: int,
    parsed_successfully: int,
    confirmed_changes: int,
    sample_records: list[dict],
    all_warnings: list[str],
) -> Path:
    """
    Write a structured JSON validation report for the OCR run.

    This report summarizes whether OCR actually worked on this video,
    what backend was used, and what the main blocker was if parsing failed.
    """
    report = {
        "ocr_backend": {
            "name": backend_name,
            "binary_path": backend_binary_path,
            "was_available": backend_available,
        },
        "roi": roi,
        "summary": {
            "total_ocr_reads": total_reads,
            "parsed_successfully": parsed_successfully,
            "confirmed_score_changes": confirmed_changes,
            "parse_failure_rate": round(
                1.0 - (parsed_successfully / total_reads) if total_reads > 0 else 1.0, 4
            ),
        },
        "all_warnings": sorted(set(all_warnings)),
        "sample_reads": sample_records[:50],  # cap at 50 to keep file manageable
        "diagnosis": _diagnose_ocr_status(
            backend_available, parsed_successfully, total_reads, confirmed_changes, all_warnings,
        ),
    }
    report_path = debug_dir / "ocr_validation_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report_path


def _diagnose_ocr_status(
    backend_available: bool,
    parsed_successfully: int,
    total_reads: int,
    confirmed_changes: int,
    warnings: list[str],
) -> str:
    """Produce a human-readable diagnosis of the OCR run."""
    if not backend_available:
        return "OCR backend is not available. Install tesseract or easyocr."
    if total_reads == 0:
        return "No frames were sampled. Video may be unreadable or too short."
    if parsed_successfully == 0:
        reasons = []
        if "ocr_empty_text" in warnings:
            reasons.append("OCR returned empty text on all frames")
        if "ocr_backend_error" in " ".join(warnings):
            reasons.append("OCR backend errors occurred")
        if "scoreboard_parse_failed" in warnings:
            reasons.append("Score patterns not found in OCR output — ROI may be wrong or scoreboard unreadable")
        if "ocr_confidence_too_low" in warnings:
            reasons.append("OCR text detected but confidence too low")
        if not reasons:
            reasons.append("No scores parsed — check ROI coordinates and preprocessing")
        return "OCR ran but no scores parsed. Possible causes: " + "; ".join(reasons)
    if confirmed_changes == 0:
        return (
            f"OCR parsed scores in {parsed_successfully}/{total_reads} frames, "
            "but no sustained scoreboard change was confirmed. "
            "This may mean the score did not change during the video, "
            "or the hold duration / consensus threshold is too strict."
        )
    return (
        f"OCR working: {confirmed_changes} score change(s) confirmed "
        f"from {parsed_successfully}/{total_reads} successful reads."
    )
