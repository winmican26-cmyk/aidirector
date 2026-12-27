from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Tuple


@dataclass
class PipelineConfig:
    """
    Central config for scoreboard validation and downstream anchor generation.
    """

    # IO
    workspace_dir: Path = Path("workspace")
    model_dir: Path = Path("models")
    pipeline_execution_mode: str = "allow_fallback"
    truth_source_tracking_enabled: bool = True
    strict_real_blocks_synthetic_generation: bool = True
    strict_real_blocks_reconstructed_outputs: bool = True
    allow_fallback_render_modes: bool = True
    allow_fallback_metadata_modes: bool = True
    surface_truth_state_in_ui: bool = True
    surface_truth_state_in_api: bool = True
    max_upload_size_bytes: int = 2_362_232_012   # ~2.2 GB hard limit
    soft_upload_limit_bytes: int = 2_147_483_648  # 2.0 GB — warn above this
    upload_pipeline_enabled: bool = True
    normalized_upload_errors_enabled: bool = True
    stage_contracts_enabled: bool = True
    orchestrator_decomposition_enabled: bool = True
    pipeline_stage_timeout_sec: int = 1800
    auto_kickoff_after_upload_enabled: bool = True
    durable_job_runner_enabled: bool = True
    job_store_path: Path = Path("workspace/job_store.sqlite3")
    job_retry_limit: int = 3
    job_poll_interval_sec: float = 0.5
    # Number of parallel job-worker threads inside a single server process.
    # Increase to process multiple uploads concurrently (e.g. 4 for a 4-core machine).
    # For multi-process deployments (PostgreSQL + gunicorn) set this to 1 and scale via
    # OMEGACLIPS_WORKERS in start_production.py instead.
    job_worker_count: int = 1
    mark_running_jobs_interrupted_on_startup: bool = True
    persist_stage_checkpoints: bool = True
    persist_job_trace: bool = True
    allow_whole_job_retry: bool = True
    allow_stage_resume: bool = False

    # Video sampling
    sample_fps: float = 2.0
    analysis_stride: int = 1

    # Output policy
    target_shorts: int = 12
    max_shorts: int = 20
    min_clip_len: float = 8.0
    max_clip_len: float = 14.0
    pre_event_pad: float = 6.0
    post_event_pad: float = 8.0
    min_gap_between_clips: float = 12.0

    # Demo mode configuration
    demo_mode_enabled: bool = False
    demo_min_clip_count: int = 5
    demo_ideal_clip_count: int = 8
    demo_max_clip_count: int = 12
    demo_skip_scoreboard_ocr: bool = True
    demo_query_boost_enabled: bool = True
    demo_surface_event_labels: bool = True

    # Goal scoring
    min_goal_score: float = 0.78
    min_replay_score: float = 0.70
    min_overall_event_score: float = 0.72
    min_scoreboard_confidence: float = 0.35

    # Scoreboard OCR — backend selection
    ocr_backend: Optional[str] = None  # None=auto, "tesseract", "easyocr", "null"
    tesseract_cmd: Optional[str] = None  # explicit path to tesseract binary
    easyocr_gpu: bool = False  # whether to use GPU for EasyOCR

    # Scoreboard OCR — region of interest (x1, y1, x2, y2) in pixel coords
    scoreboard_roi: Optional[Tuple[int, int, int, int]] = None

    # Scoreboard OCR — sampling and confidence
    ocr_interval_sec: float = 1.0
    scoreboard_change_hold_sec: float = 4.0
    min_ocr_confidence: float = 0.30
    min_parsed_score_confidence: float = 0.40

    # Scoreboard OCR — preprocessing
    ocr_upscale_factor: float = 2.0
    ocr_blur_ksize: int = 3
    ocr_use_adaptive_threshold: bool = True
    ocr_adaptive_block_size: int = 11
    ocr_adaptive_c: int = 2

    # Audio
    audio_window_sec: float = 2.5
    audio_peak_z: float = 2.0
    audio_step_sec: float = 0.5

    # Reframing
    output_width: int = 1080
    output_height: int = 1920
    crop_smoothing: float = 0.85
    favor_ball_weight: float = 0.65
    favor_player_weight: float = 0.35

    # Labels
    class_names: tuple[str, ...] = ("player", "goalkeeper", "ball", "referee")

    # Debug
    save_debug_json: bool = True
    save_debug_frames: bool = False
    save_ocr_debug: bool = True
    save_ocr_crops: bool = False
    ocr_validation_frames: int = 5

    # Input validation
    validation_timestamps: Optional[List[float]] = None
    min_broadcast_duration_sec: float = 60.0
    min_score_evidence_count: int = 1
    promo_reject_threshold: int = 2

    # Asset intake
    explicit_input_path: Optional[str | Path] = None
    validation_mode: str = "score_change"  # Defaulting to score_change as requested
    calibration_mode: str = "auto"
    ocr_sample_count: int = 8

    # Scoreboard stability
    stability_timestamps: Optional[List[float]] = None
    stability_window_start_sec: Optional[float] = None
    stability_window_end_sec: Optional[float] = None
    stability_step_sec: float = 2.0
    stability_min_success_rate: float = 0.10
    stability_confirmation_count: int = 2
    roi_refinement_margin: int = 8

    # Scoreboard precision
    preprocessing_variants: Optional[List[str]] = None
    precision_timestamps: Optional[List[float]] = None
    subcrop_refinement_margin: int = 10
    precision_target: float = 0.08
    max_tolerated_nonsense_state_count: int = 3

    # Scorebug segmentation
    segmentation_templates: Optional[List[str]] = None
    segmentation_precision_target: float = 0.10
    clock_segment_required: bool = True
    numeric_band_bias: bool = False

    # Core stability logic (STRENGTHENED)
    score_confirmation_count: int = 3
    change_confirmation_count: int = 2
    min_stable_duration: float = 2.0
    sampling_interval_seconds: float = 1.0

    # Null-gap handling
    max_null_gap_seconds: float = 4.0

    # Transition gating
    min_pre_change_stable_seconds: float = 2.0
    min_post_change_stable_seconds: float = 2.0

    # Jump-cut recovery (Structural Discontinuity)
    jump_cut_max_null_gap: float = 5.0
    jump_cut_max_clock_jump: float = 120.0
    jump_cut_min_confidence: float = 0.92
    plausibility_max_score: int = 5

    # Scoreboard anchor for downstream event localization
    max_anchor_backtrack_seconds: float = 20.0

    # Goal-candidate windowing around confirmed score changes
    goal_candidate_pre_window_seconds: float = 20.0
    goal_candidate_post_window_seconds: float = 12.0
    goal_candidate_tight_window_seconds: float = 8.0
    goal_candidate_variants_per_change: int = 3

    # Goal-window ranking
    window_ranking_audio_weight: float = 0.35
    window_ranking_score_context_weight: float = 0.30
    window_ranking_shot_change_weight: float = 0.20
    window_ranking_reaction_weight: float = 0.15
    window_ranking_min_evidence_threshold: float = 0.15
    window_ranking_use_audio: bool = True
    window_ranking_use_score_context: bool = True
    window_ranking_use_shot_change: bool = True
    window_ranking_use_reaction_heuristic: bool = True
    window_ranking_tie_break_behavior: str = "higher_context_then_earlier_start"
    window_ranking_shot_change_threshold: float = 18.0
    window_ranking_frame_sample_step: float = 1.0
    goal_action_audio_weight: float = 0.20
    goal_action_score_context_weight: float = 0.40
    goal_action_shot_change_weight: float = 0.25
    goal_action_reaction_weight: float = 0.05
    goal_action_tight_window_weight: float = 0.10
    goal_action_post_confirmation_tail_penalty_weight: float = 0.20
    reaction_audio_weight: float = 0.25
    reaction_score_context_weight: float = 0.15
    reaction_shot_change_weight: float = 0.10
    reaction_reaction_weight: float = 0.35
    reaction_post_confirmation_bonus_weight: float = 0.15

    # Action tightening
    action_tightening_window_sizes: Optional[List[float]] = None
    action_tightening_step_seconds: float = 2.0
    action_tightening_audio_weight: float = 0.20
    action_tightening_score_context_weight: float = 0.30
    action_tightening_shot_change_weight: float = 0.25
    action_tightening_distance_to_change_weight: float = 0.25
    action_tightening_max_final_clip_length: float = 18.0
    action_tightening_distance_scale_seconds: float = 12.0

    # Micro localization
    micro_window_sizes: Optional[List[float]] = None
    micro_window_step_seconds: float = 1.0
    micro_localization_audio_weight: float = 0.25
    micro_localization_score_context_weight: float = 0.20
    micro_localization_shot_change_weight: float = 0.20
    micro_localization_proximity_weight: float = 0.20
    micro_localization_burst_weight: float = 0.15
    micro_localization_preferred_max_clip_length: float = 8.0
    micro_localization_proximity_scale_seconds: float = 6.0

    # Reaction refinement
    reaction_refinement_window_sizes: Optional[List[float]] = None
    reaction_refinement_step_seconds: float = 1.0
    reaction_refinement_max_clip_length: float = 14.0
    reaction_refinement_distance_scale_seconds: float = 10.0
    reaction_refinement_aftermath_target_seconds: float = 8.0
    celebration_audio_weight: float = 0.30
    celebration_tail_weight: float = 0.30
    celebration_shot_change_weight: float = 0.15
    celebration_confirmation_proximity_weight: float = 0.25
    aftermath_audio_weight: float = 0.20
    aftermath_tail_weight: float = 0.35
    aftermath_shot_change_weight: float = 0.15
    aftermath_confirmation_distance_weight: float = 0.30

    # Replay clustering
    replay_clustering_window_sizes: Optional[List[float]] = None
    replay_clustering_step_seconds: float = 1.0
    replay_clustering_shot_change_weight: float = 0.35
    replay_clustering_cut_cluster_weight: float = 0.25
    replay_clustering_delayed_start_weight: float = 0.25
    replay_clustering_aftermath_overlap_weight: float = 0.15
    replay_clustering_shot_change_burst_threshold: float = 0.45
    replay_clustering_min_score: float = 0.45
    replay_clustering_delay_target_seconds: float = 4.0

    # Smart crop / Shorts formatting
    enable_smart_crop: bool = True
    crop_smoothing_factor: float = 0.85
    crop_motion_weight: float = 0.75
    crop_center_bias: float = 0.25
    smart_crop_target_width: int = 1080
    smart_crop_target_height: int = 1920
    smart_crop_motion_focus_weight: float = 0.75
    smart_crop_max_horizontal_shift_ratio: float = 0.35
    smart_crop_motion_threshold: float = 4.0
    smart_crop_fallback_to_center: bool = True

    # Captions
    default_caption_preset: str = "white_green_white"
    caption_position: str = "lower_third"
    caption_font_scale: float = 2.2
    caption_stroke_thickness: int = 8
    caption_shadow_offset: int = 6
    caption_max_lines: int = 3
    caption_safe_margin_x: int = 64
    caption_safe_margin_y: int = 180
    caption_preset: Optional[str] = None
    caption_tone_style_mode: str = "balanced"
    caption_max_words_per_line: int = 3
    allow_score_in_caption: bool = True
    preferred_copy_aggressiveness: str = "medium"
    copy_template_selection_mode: str = "deterministic"
    enabled_product_types: Optional[List[str]] = None
    final_delivery_product_types: Optional[List[str]] = None
    render_action_output: bool = True
    render_celebration_output: bool = True
    render_replay_like_output: bool = True
    emit_intermediate_artifacts: bool = True
    include_debug_bundle: bool = True
    final_delivery_dir_name: str = "final_delivery"
    final_delivery_intermediate_mode: str = "reference"
    max_events_to_process: int = 5
    event_selection_mode: str = "all"
    specific_event_indices: Optional[List[int]] = None
    per_event_output_prefix: str = "event"
    continue_after_event_failure: bool = True
    validation_asset_list: Optional[List[str]] = None
    asset_comparison_mode: str = "baseline_vs_rest"
    continue_on_asset_failure: bool = True
    high_confidence_threshold: float = 0.75
    medium_confidence_threshold: float = 0.55
    review_confidence_threshold: float = 0.35
    confidence_tier_high_label: str = "high_confidence"
    confidence_tier_medium_label: str = "medium_confidence"
    confidence_tier_review_label: str = "review_only"
    confidence_tier_reject_label: str = "reject"
    confidence_score_change_weight: float = 0.40
    confidence_action_weight: float = 0.25
    confidence_reaction_weight: float = 0.15
    confidence_replay_weight: float = 0.10
    confidence_blocker_penalty_per_issue: float = 0.08
    confidence_reaction_collapse_penalty: float = 0.12
    render_high_confidence_events: bool = True
    render_medium_confidence_events: bool = True
    render_review_tier_events: bool = False
    render_reject_tier_events: bool = False
    force_render_reject_tier_events: bool = False
    render_status_rendered_label: str = "rendered"
    render_status_skipped_label: str = "skipped"
    include_review_queue: bool = True
    include_reject_in_review_queue: bool = True
    review_queue_asset_limit: int = 10
    review_queue_event_limit: int = 50

    # Review session actions (Batch 91)
    review_session_actions_enabled: bool = True
    review_session_high_confidence_threshold: float = 0.70
    review_session_low_confidence_threshold: float = 0.40
    review_session_rebuild_on_effective_change_only: bool = True
    review_session_default_batch_order: list[str] | None = None
    review_session_max_actions_per_run: int = 20

    # Review session history and rollback (Batch 92)
    review_session_history_enabled: bool = True
    review_session_rollback_enabled: bool = True
    max_review_session_history_entries: int = 0
    review_session_history_include_snapshots: bool = True
    review_session_rollback_rebuild_on_effective_change_only: bool = True

    # Reviewer identity, timestamps, and action log (Batch 93)
    reviewer_identity_enabled: bool = True
    default_reviewer_id: str = "unknown_reviewer"
    review_action_log_enabled: bool = True
    max_review_action_log_entries: int = 0
    review_time_mode: str = "generated_iso"

    # Reviewer conflict detection, stale-state protection, and optimistic concurrency (Batch 94)
    review_conflict_detection_enabled: bool = True
    review_optimistic_concurrency_enabled: bool = True
    review_conflict_log_enabled: bool = True
    max_review_conflict_log_entries: int = 0
    review_state_hash_enabled: bool = True
    review_revision_required_for_session_actions: bool = False

    # Reviewer assignment, ownership claims, and soft-lock workflow (Batch 95)
    review_assignment_enabled: bool = True
    review_soft_lock_enabled: bool = True
    review_soft_lock_duration_minutes: int = 30
    review_assignment_override_enabled: bool = True
    review_assignment_required_for_decision_actions: bool = True
    review_assignment_required_for_note_actions: bool = False
    review_assignment_allow_self_release_only: bool = True
    review_assignment_log_enabled: bool = True
    max_review_assignment_log_entries: int = 0
    review_queue_prioritize_current_reviewer_claims: bool = True

    # Reviewer inbox, saved filters, and personalized worklists (Batch 96)
    reviewer_inbox_enabled: bool = True
    review_saved_filters_enabled: bool = True
    reviewer_inbox_hide_assigned_to_others_by_default: bool = True
    reviewer_inbox_default_include_material_changes: bool = True
    reviewer_inbox_default_include_new_candidates: bool = True
    max_saved_filters_per_reviewer: int = 25
    max_reviewer_inbox_entries: int = 0

    # Structured review annotations, tags, and evidence cards (Batch 97)
    review_annotations_enabled: bool = True
    review_evidence_cards_enabled: bool = True
    review_annotations_allow_custom_tags: bool = False
    max_annotation_tags_per_reel: int = 20
    max_annotation_summary_length: int = 500
    max_evidence_points_per_card: int = 8
    max_risk_points_per_card: int = 8

    # Override suggestions, smart filters, and evidence-aware queue boosts (Batch 98)
    review_override_suggestions_enabled: bool = True
    review_smart_filters_enabled: bool = True
    review_queue_boosts_enabled: bool = True
    high_confidence_override_suggestion_threshold: float = 0.70
    low_confidence_exclusion_suggestion_threshold: float = 0.40
    max_override_suggestions_per_run: int = 0
    max_smart_filters_per_run: int = 0
    max_boosted_queue_entries: int = 0

    # Reviewer workload balancing, assignment suggestions, conflict surfacing (Batch 99)
    reviewer_workload_enabled: bool = True
    review_assignment_suggestions_enabled: bool = True
    review_conflict_surface_enabled: bool = True
    reviewer_workload_very_high_threshold: int = 20
    reviewer_workload_high_threshold: int = 14
    reviewer_workload_medium_threshold: int = 8
    reviewer_workload_low_threshold: int = 1
    max_assignment_suggestions_per_run: int = 0
    max_conflict_entries_per_run: int = 0
    allow_assignment_suggestions_from_expired_claims_only: bool = False
    conflict_surface_repeated_mutation_threshold: int = 3
    prefer_reviewer_continuity_for_overridden_reels: bool = True

    # Reviewer performance analytics, decision consistency, pattern insights (Batch 100)
    reviewer_performance_analytics_enabled: bool = True
    reviewer_decision_consistency_enabled: bool = True
    reviewer_pattern_insights_enabled: bool = True
    reviewer_high_confidence_threshold: float = 0.70
    reviewer_low_confidence_threshold: float = 0.40
    reviewer_override_rate_high_threshold: float = 0.35
    reviewer_rejection_rate_high_threshold: float = 0.45
    reviewer_confirmation_rate_strong_threshold: float = 0.75
    reviewer_consistency_low_threshold: float = 0.55
    minimum_events_for_reviewer_profile: int = 5
    minimum_pattern_group_size_for_consistency: int = 2
    max_reviewer_pattern_insights_per_run: int = 0

    # Reviewer recommendation engine and adaptive review routing (Batch 101)
    reviewer_recommendation_engine_enabled: bool = True
    adaptive_review_routing_enabled: bool = True
    reviewer_fit_matrix_enabled: bool = True
    reviewer_fit_workload_weight: float = 0.20
    reviewer_fit_consistency_weight: float = 0.20
    reviewer_fit_continuity_weight: float = 0.20
    reviewer_fit_behavior_weight: float = 0.15
    reviewer_fit_annotation_affinity_weight: float = 0.10
    reviewer_fit_conflict_penalty_weight: float = 0.15
    minimum_reviewer_fit_score: float = 0.20
    minimum_recommendation_confidence: float = 0.15
    prefer_current_reviewer_for_overridden_reels: bool = True
    prefer_machine_aligned_reviewers_for_high_confidence_reels: bool = True
    prefer_selective_overriders_for_excluded_high_interest_reels: bool = True
    avoid_low_consistency_reviewers_for_material_change_reels: bool = True
    max_reviewer_recommendations_per_run: int = 0
    max_adaptive_review_routes_per_run: int = 0

    # Reviewer action recommendations and session planning (Batch 102)
    reviewer_action_recommendations_enabled: bool = True
    review_session_plan_builder_enabled: bool = True
    review_session_plan_presets_enabled: bool = True
    max_reviewer_action_recommendations_per_run: int = 0
    max_review_session_plans_per_run: int = 0
    max_review_session_plan_actions: int = 10
    max_review_session_plan_presets_per_run: int = 0
    prefer_safe_batch_actions_first: bool = True
    prefer_manual_resolution_for_conflicts: bool = True
    prefer_override_actions_to_stay_manual: bool = True
    prefer_claim_before_decision_for_unowned_reels: bool = True
    high_confidence_fast_path_threshold: float = 0.80
    low_confidence_cleanup_threshold: float = 0.40
    material_change_manual_review_threshold: float = 0.10
    expiring_claim_minutes_threshold: float = 5.0

    # Executable session plans, dry-run previews, guarded one-click application (Batch 103)
    review_plan_execution_enabled: bool = True
    review_plan_dry_run_enabled: bool = True
    review_plan_execution_guardrails_enabled: bool = True
    allow_safe_batch_plan_execution: bool = True
    allow_pin_actions_in_safe_execution: bool = False
    allow_claim_actions_in_safe_execution: bool = True
    allow_reject_actions_in_safe_execution: bool = True
    allow_approve_actions_in_safe_execution: bool = True
    allow_refresh_claim_actions_in_safe_execution: bool = True
    allow_release_claim_actions_in_safe_execution: bool = True
    allow_override_actions_in_plan_execution: bool = False
    allow_conflict_actions_in_plan_execution: bool = False
    allow_second_review_actions_in_plan_execution: bool = False
    review_plan_execution_default_mode: str = "safe_apply_with_preview"
    max_review_plan_actions_per_execution: int = 20
    max_review_plan_preview_entries: int = 50
    review_plan_rebuild_on_effective_change_only: bool = True

    # Human-in-the-loop execution console, confirmations, receipts (Batch 104)
    review_execution_console_enabled: bool = True
    review_execution_confirmation_enabled: bool = True
    review_execution_receipts_enabled: bool = True
    review_execution_console_require_checklists: bool = True
    review_execution_console_allow_partial_confirmation: bool = True
    review_execution_console_allow_deferred_actions: bool = True
    review_execution_console_default_confirmation_mode: str = "partial"
    max_execution_console_actions: int = 50
    max_execution_checklist_items: int = 20
    max_execution_receipt_actions: int = 50
    execution_receipt_include_blocked_actions: bool = True
    execution_receipt_include_rejected_actions: bool = True
    execution_receipt_include_deferred_actions: bool = True

    # Receipt-bound execution, history, rollback linkage (Batch 105)
    review_receipt_execution_enabled: bool = True
    review_execution_history_enabled: bool = True
    review_execution_rollback_link_enabled: bool = True
    max_receipt_execution_actions: int = 50
    execution_history_append_only: bool = True
    rollback_enable_for_receipt_execution: bool = True
    rollback_max_mutations_per_execution: int = 100

    # Executable receipt rollback + rollback history (Batch 106)
    review_receipt_rollback_runner_enabled: bool = True
    review_execution_rollback_history_enabled: bool = True
    max_receipt_rollback_targets: int = 100
    prevent_double_execution_rollback: bool = True
    rollback_rebuild_reviewed_export_on_effective_change: bool = True
    rollback_restore_assignment_state: bool = True
    rollback_restore_review_state: bool = True

    # Post-execution outcome tracking and state diff (Batch 107)
    review_outcome_tracking_enabled: bool = True
    review_state_diff_enabled: bool = True
    max_review_state_diff_candidates: int = 0
    max_review_outcome_diff_entries: int = 0
    include_annotation_changes_in_outcome_tracking: bool = True
    include_assignment_changes_in_outcome_tracking: bool = True
    include_export_membership_changes_in_outcome_tracking: bool = True

    # Unified audit timeline and event stream (Batch 108)
    unified_audit_timeline_enabled: bool = True
    audit_event_normalizer_enabled: bool = True
    max_unified_audit_events: int = 0
    max_audit_events_per_candidate: int = 0
    max_audit_events_per_reviewer: int = 0
    include_outcome_events_in_timeline: bool = True
    include_review_action_events_in_timeline: bool = True
    include_session_events_in_timeline: bool = True
    include_execution_events_in_timeline: bool = True
    include_rollback_events_in_timeline: bool = True

    # Operator dashboard summary and health surface (Batch 109)
    operator_dashboard_summary_enabled: bool = True
    dashboard_alerts_enabled: bool = True
    max_operator_alerts: int = 10
    max_operator_attention_candidates: int = 10
    max_operator_boosted_candidates: int = 10
    pending_review_alert_threshold: int = 5
    conflict_alert_threshold: int = 1
    very_high_workload_alert_threshold: int = 1
    safe_actions_ready_alert_threshold: int = 1
    include_idle_reviewers_in_dashboard: bool = True
    include_recent_activity_in_dashboard: bool = True

    # UI binding contract and view models (Batch 110)
    ui_binding_contract_enabled: bool = True
    ui_view_models_enabled: bool = True
    ui_contract_version: str = "1.0"
    max_dashboard_attention_cards: int = 12
    max_dashboard_boosted_cards: int = 12
    max_review_queue_cards: int = 100
    max_reviewer_inbox_cards: int = 100
    max_reel_detail_entries: int = 200
    max_execution_console_cards: int = 100
    max_session_plan_cards: int = 50
    max_audit_timeline_cards: int = 200
    include_schema_notes_in_ui_contract: bool = True
    include_field_guarantees_in_ui_contract: bool = True

    # UI action contract and submit payloads (Batch 111)
    ui_action_contract_enabled: bool = True
    ui_action_payloads_enabled: bool = True
    ui_action_responses_enabled: bool = True
    ui_action_contract_version: str = "1.0"
    max_ui_confirmation_decisions: int = 200
    max_ui_annotation_tags_per_update: int = 20
    max_ui_client_context_fields: int = 10
    require_note_for_reject_action: bool = False
    require_note_for_override_action: bool = True
    require_reviewer_id_for_ui_write_actions: bool = False
    include_payload_echo_in_ui_action_responses: bool = True

    # Thin API facade and artifact-backed handlers (Batch 112)
    api_facade_enabled: bool = True
    api_facade_spec_enabled: bool = True
    api_facade_routes_enabled: bool = True
    api_facade_handlers_enabled: bool = True
    api_facade_version: str = "v1"
    api_facade_contract_version: str = "1.0"
    max_api_routes: int = 100
    max_api_response_errors: int = 50
    api_facade_allow_preview_only_write_handlers: bool = True
    api_facade_return_safe_empty_reads_when_missing: bool = True
    api_facade_include_handler_notes_in_spec: bool = True

    include_review_previews: bool = True
    max_preview_windows_per_review_event: int = 2
    review_packet_mode: str = "compact"
    include_action_preview_references: bool = True
    include_reaction_preview_references: bool = True

    # Football Intelligence: Ball tracking foundation (Batch FI-1)
    ball_tracking_enabled: bool = True
    ball_candidate_min_area: int = 6
    ball_candidate_max_area: int = 400
    ball_candidate_min_circularity: float = 0.35
    ball_candidate_max_aspect_ratio_delta: float = 0.75
    ball_tracking_max_frame_jump: int = 4
    ball_tracking_max_pixel_jump: float = 80.0
    ball_tracking_min_track_length: int = 5
    ball_tracking_min_confidence: float = 0.20
    ball_tracking_use_motion_gate: bool = True
    ball_tracking_use_field_mask_gate: bool = True
    ball_tracking_use_whiteness_prior: bool = True
    ball_tracking_use_size_prior: bool = True
    ball_tracking_use_linear_motion_bonus: bool = True
    ball_tracking_event_context_enabled: bool = True
    ball_tracking_affects_event_quality: bool = False
    ball_tracking_affects_candidate_confidence: bool = False

    # Football Intelligence: Ball Tracking Upgrade (Batch FI-10)
    ball_tracking_upgrade_enabled: bool = True
    temporal_smoothing_window: int = 5
    temporal_smoothing_strength: float = 0.6
    max_interpolation_gap: int = 4
    max_carry_forward_gap: int = 6
    max_plausible_jump_distance: float = 100.0
    noise_rejection_threshold: float = 0.3
    action_center_reliability_threshold: float = 0.50

    strong_upgraded_ball_track_threshold: float = 0.70
    moderate_upgraded_ball_track_threshold: float = 0.50
    weak_upgraded_ball_track_threshold: float = 0.30

    # Football Intelligence: Event Typing (Batch FI-11)
    event_typing_inference_enabled: bool = True

    event_typing_missing_ball_penalty_max: float = 0.20
    event_typing_weak_open_play_penalty_max: float = 0.18
    event_typing_weak_terminal_penalty_max: float = 0.16
    event_typing_fake_aftermath_penalty_max: float = 0.14
    event_typing_chaotic_non_action_penalty_max: float = 0.12

    event_typing_affects_candidate_confidence: bool = True
    event_type_adjustment_max_boost: float = 0.14
    event_type_adjustment_max_penalty: float = 0.20

    # Football Intelligence: Highlight Packaging (Batch FI-12)
    highlight_packaging_enabled: bool = True
    highlight_packaging_min_duration: float = 7.0
    highlight_packaging_max_duration: float = 12.0
    highlight_packaging_peak_center_ratio: float = 0.55
    highlight_packaging_dead_air_threshold: float = 0.40
    highlight_packaging_peak_edge_threshold: float = 1.5

    packaging_affects_candidate_confidence: bool = True
    packaging_adjustment_max_boost: float = 0.10
    packaging_adjustment_max_penalty: float = 0.12

    # Football Intelligence: Smart Crop Framing (Batch FI-13)
    smart_crop_framing_enabled: bool = True
    smart_crop_target_aspect_ratio: str = "9:16"
    smart_crop_target_width_ratio: float = 9.0
    smart_crop_target_height_ratio: float = 16.0
    smart_crop_temporal_smoothing_strength: float = 0.65
    smart_crop_max_crop_movement_per_frame: float = 40.0
    smart_crop_fallback_stability_bias: float = 0.50
    smart_crop_replay_stability_bias: float = 0.60
    smart_crop_scoreboard_avoidance_bias: float = 0.50
    smart_crop_framing_boost_cap: float = 0.12
    smart_crop_framing_penalty_cap: float = 0.18
    smart_crop_high_quality_framing_threshold: float = 0.70
    smart_crop_low_quality_framing_threshold: float = 0.35

    smart_crop_affects_candidate_confidence: bool = True
    smart_crop_affects_ranking: bool = True
    smart_crop_affects_export: bool = True

    # Refine the Game: Render Composition (Batch RG-1)
    render_composition_enabled: bool = True
    render_canvas_width: int = 1080
    render_canvas_height: int = 1920
    render_subtitle_lower_band_ratio: float = 0.20
    render_action_protection_margin_ratio: float = 0.12
    render_scoreboard_protection_margin_ratio: float = 0.08
    render_max_safe_text_overlap_ratio: float = 0.15
    render_composition_boost_cap: float = 0.10
    render_composition_penalty_cap: float = 0.15
    render_high_quality_threshold: float = 0.70
    render_low_quality_threshold: float = 0.35
    render_text_stability_threshold: float = 0.50
    render_min_text_confidence_threshold: float = 0.25

    render_composition_affects_candidate_confidence: bool = True
    render_composition_affects_ranking: bool = True
    render_composition_affects_export: bool = True

    # Refine the Game: Caption / Commentary Generation (Batch RG-2)
    caption_generation_enabled: bool = True
    caption_max_primary_words: int = 5
    caption_max_secondary_words: int = 6
    caption_max_commentary_words: int = 12
    caption_truth_safety_threshold: float = 0.55
    caption_strong_hook_threshold: float = 0.75
    caption_suppression_threshold: float = 0.30
    caption_generation_boost_cap: float = 0.10
    caption_generation_penalty_cap: float = 0.15
    caption_layout_confidence_threshold: float = 0.40
    caption_timing_fit_threshold: float = 0.50
    caption_allow_commentary_light_mode: bool = True
    caption_allow_two_stage_caption: bool = True
    caption_intelligence_upgrade_enabled: bool = True
    caption_variation_enabled: bool = True
    caption_two_stage_variation_enabled: bool = True
    max_caption_family_repetition_ratio: float = 0.45
    caption_repetition_warning_threshold: float = 0.34
    caption_intelligence_quality_threshold: float = 0.60
    caption_fallback_seed_strategy: str = "candidate_key_event_time"
    allow_safe_two_stage_reactions: bool = True

    caption_generation_affects_candidate_confidence: bool = True
    caption_generation_affects_ranking: bool = True
    caption_generation_affects_export: bool = True

    # Refine the Game: Final Render + Export Engine (Batch RG-3)
    final_render_export_enabled: bool = True
    export_manifest_version: str = "1.0"
    max_render_plans_per_job: int = 50
    crop_keyframe_reduction_tolerance: float = 0.02
    minimum_render_readiness_threshold: float = 0.60
    warning_render_readiness_threshold: float = 0.45
    suppression_render_readiness_threshold: float = 0.25
    publish_ready_threshold: float = 0.85
    render_export_boost_cap: float = 0.10
    render_export_penalty_cap: float = 0.15
    top_export_candidates_cap: int = 10
    allow_ready_with_warnings: bool = True

    final_render_export_affects_candidate_confidence: bool = True
    final_render_export_affects_ranking: bool = True
    final_render_export_affects_export: bool = True

    # Refine the Game: Render Execution Engine (Batch RG-4)
    render_execution_enabled: bool = True
    render_registry_version: str = "1.0"
    render_output_dir_pattern: str = "exports"
    render_target_output_width: int = 1080
    render_target_output_height: int = 1920
    render_duration_tolerance: float = 0.5
    render_timeout_sec: int = 60
    render_crop_interpolation_mode: str = "linear"
    render_overlay_enabled: bool = True
    render_min_valid_qc_threshold: float = 0.50
    render_warning_qc_threshold: float = 0.35
    render_max_attempts_per_job: int = 50
    render_execution_boost_cap: float = 0.08
    render_execution_penalty_cap: float = 0.12

    render_execution_affects_candidate_confidence: bool = True
    render_execution_affects_ranking: bool = True
    render_execution_affects_export: bool = True

    # RG-9 Long-form highlight generator (11–13 min match video)
    long_form_enabled: bool = True
    long_form_target_duration_min_sec: float = 660.0   # 11 min
    long_form_target_duration_max_sec: float = 780.0   # 13 min
    long_form_variant_count: int = 1
    long_form_min_clips: int = 8
    long_form_max_clips: int = 40
    long_form_enable_audio_normalization: bool = True
    long_form_enable_transitions: bool = True
    long_form_buffer_sec: float = 7.0
    long_form_max_buffer_sec: float = 90.0
    # Priority order for long-form event inclusion
    long_form_priority_types: list[str] | None = None  # None = use default order
    long_form_output_dir_pattern: str = "long_form"
    long_form_output_filename: str = "match_highlights.mp4"

    # ── Claude AI Integration ──────────────────────────────────────────────────
    # API key — falls back to ANTHROPIC_API_KEY env var if None
    claude_api_key: Optional[str] = None
    claude_model: str = "claude-sonnet-4-6"
    # Vision-based event detection — auto-enabled when ANTHROPIC_API_KEY is present
    claude_vision_enabled: bool = True
    claude_vision_frames_per_event: int = 6
    # Viral caption generation (replaces static word banks when enabled)
    claude_caption_enabled: bool = True
    claude_caption_max_tokens: int = 128
    # Natural-language query interpretation
    claude_query_engine_enabled: bool = True
    claude_query_max_events_in_context: int = 50

    # Full-video Claude scan (discovers events heuristics miss)
    claude_full_scan_enabled: bool = True
    claude_scan_interval_sec: float = 8.0
    claude_scan_window_size_sec: float = 8.0
    claude_scan_min_confidence: float = 0.50

    # Speed-ramped long-form rendering
    lf_speed_ramping_enabled: bool = True
    lf_transition_speed_multiplier: float = 1.75
    lf_key_moment_speed_multiplier: float = 0.90
    lf_normal_speed_multiplier: float = 1.0

    # Refine the Game: Publish / Metadata / Delivery (Batch RG-7)
    publishing_layer_enabled: bool = True
    delivery_manifest_version: str = "1.0"
    publish_max_tag_count: int = 10
    publish_max_title_length: int = 60
    publish_max_description_length: int = 200
    publish_warning_threshold: float = 0.50

    # RG-Q4 Conversational Control & Feedback
    query_expansion_enabled: bool = True
    query_success_bias_threshold: float = 0.40
    query_generation_min_confidence: float = 0.50
    query_fallback_enabled: bool = True
    query_suggestions_enabled: bool = True
    query_upgrade_prompt_enabled: bool = True
    query_max_suggestions: int = 6
    query_approximate_result_enabled: bool = True
    publish_manual_review_threshold: float = 0.30
    publish_metadata_safety_threshold: float = 0.60
    publishing_boost_cap: float = 0.08
    publishing_penalty_cap: float = 0.12
    publish_enabled_platforms: list[str] | None = None  # ["youtube_shorts", "tiktok_vertical", "instagram_reels"]
    publish_allow_hashtag_generation: bool = False
    publish_allow_ready_with_warnings: bool = True

    publishing_layer_affects_candidate_confidence: bool = True
    publishing_layer_affects_ranking: bool = True
    publishing_layer_affects_delivery: bool = True

    # Refine the Game: Direct Publishing / YouTube Shorts (Batch RG-8)
    direct_publishing_enabled: bool = True
    publishing_queue_version: str = "1.0"
    publishing_history_version: str = "1.0"
    publish_target_platform: str = "youtube_shorts"
    youtube_direct_upload_enabled: bool = False
    youtube_preview_only_enabled: bool = True
    youtube_max_publish_retries: int = 2
    youtube_max_title_length: int = 100
    youtube_max_description_length: int = 5000
    youtube_max_tag_count: int = 15
    publish_allow_with_warnings: bool = True
    publish_priority_cap: float = 1.0
    publishing_execution_boost_cap: float = 0.08
    publishing_execution_penalty_cap: float = 0.12
    direct_publishing_affects_candidate_confidence: bool = True
    direct_publishing_affects_final_shortlist: bool = True

    # Growth / Distribution Layer (Batch RG-10)
    distribution_planning_enabled: bool = True
    distribution_history_enabled: bool = True
    metadata_variants_enabled: bool = True
    anti_repetition_enabled: bool = True
    platform_targeting_enabled: bool = True
    distribution_manifest_version: str = "1.0"
    max_distribution_title_variants: int = 4
    max_distribution_description_variants: int = 3
    max_distribution_tag_variants: int = 3
    max_distribution_queued_entries: int = 10
    repetition_lookback_window: int = 6
    freshness_weighting: float = 0.15
    rotation_hold_threshold: float = 0.60
    quality_hold_threshold: float = 0.55
    already_distributed_penalty_cap: float = 0.50
    distribution_platform_target_defaults: list[str] | None = None

    # YouTube account config (placeholder — real OAuth handled externally)
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_refresh_token: str = ""
    youtube_channel_id: str = ""
    youtube_upload_category: str = "Sports"  # "17" = Sports

    # Refine the Game: Dynamic Crop + Visual + Audio (Batch RG-5)
    rg5_enable_dynamic_crop: bool = True
    rg5_interpolation_mode: str = "linear"
    rg5_smoothing_strength: float = 0.45
    rg5_velocity_clamp_threshold: float = 0.04
    rg5_text_stroke_width: int = 4
    rg5_text_shadow_offset: int = 3
    rg5_default_font_scale: float = 1.0
    rg5_audio_enabled: bool = True
    rg5_audio_normalization_enabled: bool = False
    rg5_target_bitrate: str = "8M"
    rg5_render_qc_v2_threshold: float = 0.60
    rg5_jitter_threshold: float = 0.03
    rg5_overshoot_threshold: float = 0.05
    rg5_dead_follow_threshold: float = 0.15
    rg5_motion_discontinuity_threshold: float = 0.10
    rg5_motion_penalty_cap: float = 0.25
    rg5_text_readability_penalty_cap: float = 0.20
    rg5_silent_clip_penalty: float = 0.15

    # Skip the per-clip frame-extraction integrity audit — required for speed; the
    # audit seeks a full-length source video 6× per clip which is prohibitively slow.
    rg5_skip_render_integrity: bool = True

    # Cinematic Quality Settings
    rg5_cinematic_mode: bool = True
    rg5_cinematic_preset: str = "ultrafast"
    rg5_cinematic_crf: int = 23
    rg5_cinematic_audio_bitrate: str = "192k"
    rg5_cinematic_audio_channels: int = 2
    rg5_cinematic_sharpen: bool = True
    rg5_cinematic_sharpen_strength: float = 0.3
    rg5_cinematic_denoise: bool = False  # Disable for speed
    rg5_cinematic_denoise_strength: int = 3
    rg5_cinematic_color_grade: bool = True
    rg5_cinematic_contrast: float = 1.1
    rg5_cinematic_saturation: float = 1.15
    rg5_cinematic_vibrance: float = 0.1

    # Football Intelligence: Ball-aware event quality + candidate confidence (Batch FI-2)
    ball_aware_event_quality_enabled: bool = True
    ball_missing_penalty_max: float = 0.25
    ball_strong_presence_boost_max: float = 0.15
    ball_aware_candidate_confidence_enabled: bool = True
    ball_confidence_adjustment_max_boost: float = 0.10
    ball_confidence_adjustment_max_penalty: float = 0.20
    minimum_ball_support_for_positive_adjustment: float = 0.55
    minimum_ball_support_for_confidence_neutral: float = 0.40

    # Football Intelligence: Key Moment Detection (Batch FI-3)
    key_moment_detection_enabled: bool = True
    minimum_key_moment_score: float = 0.25
    strong_key_moment_threshold: float = 0.70
    moderate_key_moment_threshold: float = 0.50

    key_moment_ball_velocity_weight: float = 0.15
    key_moment_direction_change_weight: float = 0.10
    key_moment_payoff_proximity_weight: float = 0.20
    key_moment_reaction_weight: float = 0.15
    key_moment_replay_proximity_weight: float = 0.10
    key_moment_buildup_shape_weight: float = 0.10
    key_moment_box_proximity_proxy_weight: float = 0.10
    key_moment_audio_reaction_weight: float = 0.10

    key_moment_missing_ball_penalty_max: float = 0.20
    key_moment_low_support_penalty_max: float = 0.15

    candidate_key_moment_support_enabled: bool = True
    candidate_key_moment_support_boost_max: float = 0.12
    candidate_key_moment_support_penalty_max: float = 0.18

    key_moment_affects_event_quality: bool = False
    key_moment_affects_candidate_confidence: bool = True
    key_moment_affects_reel_ranking: bool = False
    key_moment_affects_final_export: bool = False

    # Football Intelligence: Attacking Phase + Danger State Inference (Batch FI-4)
    attacking_phase_inference_enabled: bool = True
    attacking_phase_affects_event_quality: bool = True
    attacking_phase_affects_candidate_confidence: bool = True

    clear_attacking_phase_threshold: float = 0.72
    developing_attack_threshold: float = 0.55
    transition_attack_threshold: float = 0.48
    low_danger_possession_threshold: float = 0.30

    attacking_phase_max_boost: float = 0.12
    attacking_phase_max_penalty: float = 0.18
    minimum_attacking_support_for_positive_adjustment: float = 0.58
    minimum_attacking_support_for_neutral_adjustment: float = 0.40

    attacking_forward_progress_weight: float = 0.22
    attacking_danger_zone_weight: float = 0.20
    attacking_continuity_weight: float = 0.16
    attacking_transition_weight: float = 0.12
    attacking_pressure_weight: float = 0.12
    attacking_ball_control_weight: float = 0.10
    attacking_reaction_support_weight: float = 0.08

    attacking_missing_ball_penalty_max: float = 0.20
    attacking_low_danger_penalty_max: float = 0.15
    attacking_erratic_penalty_max: float = 0.10

    # Football Intelligence: Decisive Action Inference (Batch FI-5)
    decisive_action_inference_enabled: bool = True

    clear_decisive_action_threshold: float = 0.78
    likely_decisive_action_threshold: float = 0.60
    possible_decisive_action_threshold: float = 0.42
    attack_without_clear_resolution_threshold: float = 0.25

    terminal_ball_speed_weight: float = 0.18
    terminal_direction_change_weight: float = 0.10
    payoff_resolution_weight: float = 0.22
    danger_peak_weight: float = 0.18
    reaction_confirmation_weight: float = 0.10
    replay_confirmation_weight: float = 0.10
    attack_resolution_weight: float = 0.12

    decisive_missing_ball_penalty_max: float = 0.22
    decisive_low_attack_context_penalty_max: float = 0.16
    decisive_weak_reaction_penalty_max: float = 0.12

    candidate_decisive_support_enabled: bool = True
    decisive_confidence_adjustment_max_boost: float = 0.14
    decisive_confidence_adjustment_max_penalty: float = 0.20
    minimum_decisive_support_for_positive_adjustment: float = 0.60
    minimum_decisive_support_for_confidence_neutral: float = 0.42

    decisive_action_affects_event_quality: bool = False
    decisive_action_affects_candidate_confidence: bool = True
    decisive_action_affects_reel_ranking: bool = False
    decisive_action_affects_final_export: bool = False

    # Football Intelligence: Terminal Outcome Typing (Batch FI-6)
    terminal_outcome_typing_enabled: bool = True

    clear_terminal_outcome_threshold: float = 0.70
    likely_terminal_outcome_threshold: float = 0.52
    possible_terminal_outcome_threshold: float = 0.35

    terminal_missing_ball_penalty_max: float = 0.22
    terminal_low_attack_context_penalty_max: float = 0.18
    terminal_low_resolution_penalty_max: float = 0.14
    terminal_chaotic_non_terminal_penalty_max: float = 0.12

    terminal_outcome_affects_candidate_confidence: bool = True
    terminal_outcome_adjustment_max_boost: float = 0.14
    terminal_outcome_adjustment_max_penalty: float = 0.20

    # Football Intelligence: Broadcast Payoff Confirmation (Batch FI-7)
    broadcast_payoff_confirmation_enabled: bool = True

    strong_broadcast_payoff_confirmation_threshold: float = 0.68
    moderate_broadcast_payoff_confirmation_threshold: float = 0.48
    weak_broadcast_payoff_confirmation_threshold: float = 0.30

    broadcast_payoff_post_event_reaction_weight: float = 0.22
    broadcast_payoff_replay_followthrough_weight: float = 0.18
    broadcast_payoff_aftermath_linger_weight: float = 0.14
    broadcast_payoff_terminal_to_payoff_alignment_weight: float = 0.16
    broadcast_payoff_danger_aftermath_confirmation_weight: float = 0.12
    broadcast_payoff_audio_shape_confirmation_weight: float = 0.08
    broadcast_payoff_aftermath_consistency_weight: float = 0.10

    broadcast_payoff_no_reaction_penalty_max: float = 0.18
    broadcast_payoff_no_replay_penalty_max: float = 0.14
    broadcast_payoff_weak_terminal_outcome_penalty_max: float = 0.20
    broadcast_payoff_abrupt_reset_penalty_max: float = 0.12

    broadcast_payoff_shot_like_replay_expectation_multiplier: float = 1.3
    broadcast_payoff_scramble_replay_expectation_multiplier: float = 1.0

    broadcast_payoff_affects_candidate_confidence: bool = True
    broadcast_payoff_adjustment_max_boost: float = 0.14
    broadcast_payoff_adjustment_max_penalty: float = 0.20

    # Football Intelligence: Scoreboard / Broadcast State Confirmation (Batch FI-8)
    scoreboard_confirmation_enabled: bool = True

    strong_scoreboard_confirmation_threshold: float = 0.65
    moderate_scoreboard_confirmation_threshold: float = 0.45
    weak_scoreboard_confirmation_threshold: float = 0.28

    scoreboard_visibility_weight: float = 0.18
    scoreboard_stability_weight: float = 0.14
    scoreboard_change_proxy_weight: float = 0.16
    game_phase_context_weight: float = 0.10
    replay_state_alignment_weight: float = 0.14
    terminal_state_alignment_weight: float = 0.14
    aftermath_state_consistency_weight: float = 0.14

    scoreboard_missing_penalty_max: float = 0.16
    unstable_state_penalty_max: float = 0.12
    weak_terminal_alignment_penalty_max: float = 0.18
    false_confirmation_penalty_max: float = 0.14

    scoreboard_confirmation_affects_candidate_confidence: bool = True
    scoreboard_adjustment_max_boost: float = 0.14
    scoreboard_adjustment_max_penalty: float = 0.20

    # Football Intelligence: Play-State Inference (Batch FI-9)
    play_state_inference_enabled: bool = True

    clear_open_play_attacking_sequence_threshold: float = 0.55
    transition_from_restart_into_open_play_threshold: float = 0.42
    set_piece_or_restart_like_sequence_threshold: float = 0.25
    stalled_or_reset_phase_threshold: float = 0.18

    play_state_open_play_continuity_weight: float = 0.20
    play_state_progressive_ball_reentry_weight: float = 0.14
    play_state_restart_shape_penalty_inverse_weight: float = 0.12
    play_state_attack_progression_alignment_weight: float = 0.16
    play_state_terminal_followthrough_compatibility_weight: float = 0.14
    play_state_tempo_escalation_weight: float = 0.12
    play_state_play_state_consensus_weight: float = 0.12

    play_state_static_setup_penalty_max: float = 0.18
    play_state_low_ball_activation_penalty_max: float = 0.14
    play_state_restart_like_shape_penalty_max: float = 0.20
    play_state_weak_attack_resolution_penalty_max: float = 0.14
    play_state_abrupt_non_play_reset_penalty_max: float = 0.10

    play_state_affects_candidate_confidence: bool = True
    play_state_adjustment_max_boost: float = 0.14
    play_state_adjustment_max_penalty: float = 0.20

    review_decision_mode: str = "config_overrides"
    default_review_decision_status: str = "unresolved"
    allow_review_approved_promotion: bool = False
    promotion_output_naming_behavior: str = "asset_event_prefixed"
    review_decision_overrides: Optional[List[dict[str, Any]]] = None
    review_promoted_enabled_product_types: Optional[List[str]] = None
    review_promoted_caption_preset: Optional[str] = None
    review_promoted_clip_length_bias: str = "shorter"
    review_promoted_allow_replay_like_output: bool = False
    review_promoted_caption_tone_style_mode: str = "balanced"
    trust_label_mode: str = "explicit"
    trusted_output_naming_pattern: str = "trusted_baseline__{original_name}"
    review_promoted_output_naming_pattern: str = "review_promoted__{original_name}"
    trust_label_location_mode: str = "folders_and_filenames"
    clip_length_bias: str = "balanced"
    evidence_card_verbosity_mode: str = "compact"
    include_evidence_cards_in_final_delivery: bool = True
    include_evidence_cards_in_review_outputs: bool = True
    enable_non_goal_event_detection: bool = False
    non_goal_audio_spike_threshold: float = 0.75
    non_goal_motion_spike_threshold: float = 6.0
    non_goal_shot_change_threshold: float = 0.45
    non_goal_aftermath_no_score_change_window: float = 12.0
    non_goal_candidate_min_score: float = 0.5
    max_non_goal_events_to_return: int = 6
    non_goal_duplicate_suppression_gap: float = 10.0
    non_goal_audio_weight: float = 0.30
    non_goal_motion_weight: float = 0.20
    non_goal_shot_change_weight: float = 0.20
    non_goal_replay_like_support_weight: float = 0.15
    non_goal_scoreboard_non_change_weight: float = 0.15
    max_non_goal_outputs: int = 3
    non_goal_min_render_threshold: float = 0.7
    non_goal_use_type_specific_thresholds: bool = True
    save_candidate_min_render_threshold: float = 0.72
    near_miss_candidate_min_render_threshold: float = 0.78
    non_goal_ranking_audio_weight: float = 0.18
    non_goal_ranking_motion_weight: float = 0.14
    non_goal_ranking_shot_change_weight: float = 0.18
    non_goal_ranking_replay_like_support_weight: float = 0.15
    non_goal_ranking_confidence_weight: float = 0.35
    save_candidate_replay_support_weight: float = 0.34
    save_candidate_reaction_shape_weight: float = 0.22
    save_candidate_audio_persistence_weight: float = 0.18
    save_candidate_late_window_weight: float = 0.16
    save_candidate_shot_change_weight: float = 0.10
    near_miss_candidate_shot_change_weight: float = 0.34
    near_miss_candidate_audio_peak_weight: float = 0.24
    near_miss_candidate_motion_weight: float = 0.18
    near_miss_candidate_early_window_weight: float = 0.14
    near_miss_candidate_low_replay_penalty_weight: float = 0.10
    blocked_shot_candidate_shot_change_weight: float = 0.28
    blocked_shot_candidate_interruption_profile_weight: float = 0.24
    blocked_shot_candidate_reaction_shape_weight: float = 0.18
    blocked_shot_candidate_audio_persistence_weight: float = 0.16
    blocked_shot_candidate_mid_replay_weight: float = 0.14
    non_goal_label_ambiguity_threshold: float = 0.08
    non_goal_label_min_margin: float = 0.05
    non_goal_ambiguous_label_behavior: str = "keep_higher_score"
    non_goal_save_ranking_bonus: float = 0.0
    non_goal_near_miss_ranking_bonus: float = 0.0
    non_goal_blocked_shot_ranking_bonus: float = 0.0
    blocked_shot_candidate_min_render_threshold: float = 0.75
    non_goal_ambiguity_render_penalty: float = 0.08
    non_goal_ambiguity_review_threshold: float = 0.68
    non_goal_render_ambiguous_events: bool = False
    non_goal_ambiguous_events_default_to_review: bool = True
    non_goal_micro_window_sizes: Optional[List[float]] = None
    non_goal_micro_window_step_seconds: float = 1.0
    non_goal_micro_localization_shot_change_weight: float = 0.30
    non_goal_micro_localization_audio_weight: float = 0.24
    non_goal_micro_localization_motion_weight: float = 0.20
    non_goal_micro_localization_replay_weight: float = 0.10
    non_goal_micro_localization_proximity_weight: float = 0.16
    non_goal_micro_localization_preferred_max_clip_length: float = 5.0
    non_goal_micro_localization_proximity_scale_seconds: float = 2.5
    enable_build_up_candidate_detection: bool = True
    build_up_search_back_window_seconds: float = 10.0
    build_up_candidate_window_sizes: Optional[List[float]] = None
    build_up_candidate_step_seconds: float = 1.0
    build_up_motion_weight: float = 0.24
    build_up_shot_change_weight: float = 0.24
    build_up_proximity_weight: float = 0.24
    build_up_event_structure_weight: float = 0.16
    build_up_audio_weight: float = 0.12
    build_up_include_non_goal_events: bool = True
    max_build_up_outputs: int = 3
    enable_dribble_candidate_detection: bool = True
    dribble_candidate_window_sizes: Optional[List[float]] = None
    dribble_candidate_step_seconds: float = 1.0
    dribble_sustained_motion_threshold: float = 6.0
    dribble_sustained_motion_threshold_score: float = 0.55
    dribble_sustained_motion_weight: float = 0.30
    dribble_directional_continuity_weight: float = 0.24
    dribble_low_cut_density_weight: float = 0.18
    dribble_attack_phase_weight: float = 0.18
    dribble_audio_support_weight: float = 0.10
    max_dribble_outputs: int = 3
    dribble_candidate_score_threshold: float = 0.55
    dribble_sequence_enabled: bool = True
    dribble_sequence_lead_in_seconds: float = 1.0
    dribble_sequence_aftermath_seconds: float = 1.0
    dribble_sequence_max_duration: float = 6.0
    dribble_sequence_min_coherence_score: float = 0.55
    allow_partial_dribble_sequences: bool = True
    max_dribble_sequence_outputs: int = 2
    dribble_sequence_ranking_weights: Optional[dict[str, float]] = None
    minimum_dribble_sequence_score: float = 0.0
    dribble_sequence_export_eligible: bool = True
    dribble_sequence_caption_copy_strict_mode: bool = True
    include_build_up_in_sequence: bool = True
    include_reaction_in_sequence: bool = True
    include_replay_like_in_sequence: bool = True
    max_sequence_outputs_per_event: int = 4
    sequence_packaging_mode: str = "structured"
    enable_sequence_merge: bool = True
    max_merged_sequence_duration: float = 30.0
    sequence_merge_include_replay_like: bool = True
    sequence_merge_include_reaction: bool = True
    sequence_merge_mode: str = "flexible"
    target_merged_sequence_duration: float = 18.0
    max_setup_contribution: float = 4.0
    min_payoff_contribution: float = 4.0
    max_reaction_contribution: float = 8.0
    replay_like_inclusion_threshold: float = 1.5
    pacing_mode: str = "balanced"
    max_final_sequence_outputs: int = 5
    final_sequence_ranking_weights: Optional[dict[str, float]] = None
    minimum_final_sequence_score: float = 0.0
    trust_tier_affects_final_sequence_ranking: bool = True
    review_promoted_sequences_rank_below_trusted_baseline: bool = True
    max_final_exports: int = 5
    bulk_export_enabled: bool = True
    bulk_export_naming_mode: str = "ranked_bundle"
    review_promoted_sequences_eligible_for_final_export: bool = True
    enable_final_export_diversity_policy: bool = True
    max_exports_per_candidate_source: Optional[int] = 2
    max_review_promoted_exports: Optional[int] = 1
    minimum_trusted_baseline_exports: int = 0
    diversity_penalty_mode: str = "soft_cap"
    diversity_selection_mode: str = "greedy_with_backfill"
    human_readable_export_names: bool = True
    export_name_mode: str = "descriptive_ranked"
    include_export_manifest: bool = True
    include_trust_label_in_export_name: bool = True
    include_event_type_in_export_name: bool = True
    enable_export_priority_tags: bool = True
    allowed_priority_tags: Optional[List[str]] = None
    trust_class_affects_export_priority_tags: bool = True
    review_promoted_outputs_may_receive_upside_tags: bool = True
    include_final_export_index: bool = True
    export_index_format: str = "json_and_md"
    include_bundle_reference_in_index: bool = True
    include_priority_tags_in_index: bool = True
    include_reason_selected_in_index: bool = True
    include_export_review_page: bool = True
    export_review_page_format: str = "html"
    include_video_preview_paths: bool = True
    include_bundle_link_in_review_page: bool = True
    include_final_export_mix_summary: bool = True
    export_mix_summary_format: str = "json_and_md"
    include_exclusion_breakdown: bool = True
    include_trust_mix: bool = True
    include_event_family_mix: bool = True

    # Player-attribution foundation
    actor_tracking_enabled: bool = True
    actor_tracking_window_padding: float = 0.25
    min_actor_track_length: int = 2
    actor_track_motion_weight: float = 0.55
    actor_track_continuity_weight: float = 0.45
    max_actor_tracks_per_window: int = 4
    actor_linking_enabled: bool = True
    actor_linking_max_time_gap: float = 8.0
    actor_linking_min_confidence: float = 0.7
    actor_link_motion_similarity_weight: float = 0.35
    actor_link_position_continuity_weight: float = 0.40
    actor_link_track_score_weight: float = 0.25
    jersey_cue_enabled: bool = True
    jersey_cue_min_confidence: float = 0.55
    jersey_cue_crop_scale: float = 2.6
    max_jersey_cue_attempts_per_actor: int = 3
    jersey_cue_merge_mode: str = "highest_confidence"
    roster_context_enabled: bool = True
    actor_side_inference_enabled: bool = True
    actor_side_inference_mode: str = "horizontal_progression"
    roster_candidate_inputs: Optional[dict[str, list[dict[str, Any]]]] = None
    min_roster_context_confidence: float = 0.55
    max_roster_candidates_per_actor: int = 3
    candidate_retrieval_enabled: bool = True
    candidate_retrieval_min_confidence: float = 0.55
    group_by_roster_candidate: bool = True
    group_by_side_plus_cue_when_no_roster_candidate: bool = True
    max_retrieved_clips_per_candidate: int = 4
    candidate_query_enabled: bool = True
    candidate_query_min_confidence: float = 0.55
    candidate_query_allow_event_type_filter: bool = True
    max_query_results_per_candidate: int = 6
    candidate_query_default_sort_mode: str = "asset_then_event_type_then_index"
    candidate_discovery_enabled: bool = True
    candidate_discovery_sort_mode: str = "clip_count_desc_then_key"
    include_event_type_mix_in_candidate_discovery: bool = True
    include_confidence_context_in_candidate_discovery: bool = True
    max_discovered_candidates: int = 0
    candidate_labels_enabled: bool = True
    candidate_label_style: str = "verbose"
    candidate_label_include_likely_prefix: bool = True
    candidate_label_use_side_names_when_available: bool = True
    candidate_label_fallback_mode: str = "candidate_ref"
    candidate_label_query_enabled: bool = True
    candidate_label_query_case_sensitive: bool = False
    candidate_label_query_allow_exact_only: bool = False
    candidate_label_query_prefer_strong_labels: bool = True
    candidate_label_query_allow_raw_key_passthrough: bool = True
    candidate_profiles_enabled: bool = True
    max_examples_per_event_type: int = 2
    candidate_profile_sort_mode: str = "clip_count_desc_then_key"
    include_confidence_context_in_candidate_profiles: bool = True
    include_linked_actor_groups_in_candidate_profiles: bool = True
    candidate_consolidation_enabled: bool = True
    candidate_consolidation_min_confidence: float = 0.65
    candidate_consolidation_require_same_side: bool = True
    candidate_consolidation_require_same_jersey_cue: bool = True
    candidate_consolidation_prefer_roster_candidate_match: bool = True
    max_profiles_per_consolidated_candidate: int = 0
    cross_asset_candidate_query_enabled: bool = True
    cross_asset_candidate_query_min_confidence: float = 0.60
    cross_asset_candidate_query_allow_event_type_filter: bool = True
    cross_asset_candidate_query_allow_asset_filter: bool = True
    max_cross_asset_query_results: int = 0
    cross_asset_candidate_profiles_enabled: bool = True
    max_cross_asset_examples_per_event_type: int = 2
    cross_asset_candidate_profile_sort_mode: str = "merge_confidence_desc_then_key"
    include_per_asset_clip_counts: bool = True
    include_merge_confidence_in_profiles: bool = True
    cross_asset_candidate_ranking_enabled: bool = True
    cross_asset_candidate_ranking_weights: Optional[dict[str, float]] = None
    minimum_cross_asset_candidate_score: float = 0.10
    max_ranked_cross_asset_candidates: int = 0
    prefer_event_diversity_in_candidate_ranking: bool = False
    candidate_clip_selection_enabled: bool = True
    max_top_overall_clips_per_candidate: int = 3
    max_top_dribble_clips_per_candidate: int = 2
    max_top_build_up_clips_per_candidate: int = 2
    candidate_clip_selection_sort_mode: str = "confidence_desc_then_index"
    candidate_clip_selection_min_confidence: float = 0.0
    candidate_export_packaging_enabled: bool = True
    candidate_export_dir_name: str = "candidate_exports"
    candidate_export_include_bundle: bool = True
    candidate_export_include_manifest: bool = True
    max_exported_clips_per_candidate: int = 0
    candidate_export_naming_mode: str = "key_label"
    candidate_reel_assembly_enabled: bool = True
    candidate_reel_order_mode: str = "overall_then_category"
    max_candidate_reel_duration: float = 0.0
    include_overall_clips_in_candidate_reel: bool = True
    include_dribble_clips_in_candidate_reel: bool = True
    include_build_up_clips_in_candidate_reel: bool = True
    candidate_reel_merge_mode: str = "concat"
    candidate_reel_presentation_enabled: bool = True
    candidate_reel_opening_card_enabled: bool = True
    candidate_reel_end_card_enabled: bool = True
    candidate_reel_overlay_enabled: bool = True
    candidate_reel_title_mode: str = "label_and_key"
    candidate_reel_presentation_output_suffix: str = "presented"
    candidate_reel_ranking_enabled: bool = True
    candidate_reel_ranking_weights: Optional[dict[str, float]] = None
    minimum_candidate_reel_score: float = 0.10
    max_ranked_candidate_reels: int = 0
    prefer_category_diversity_in_candidate_reel_ranking: bool = False
    final_candidate_reel_export_enabled: bool = True
    max_final_candidate_reel_exports: int = 3
    final_candidate_reel_export_dir_name: str = "final_candidate_reel_exports"
    final_candidate_reel_include_bundle: bool = True
    final_candidate_reel_include_manifest: bool = True
    final_candidate_reel_include_index: bool = True
    review_promoted_candidate_reels_eligible_for_final_export: bool = True
    quality_refinement_enabled: bool = True
    dribble_quality_min_score: float = 0.15
    buildup_quality_min_score: float = 0.15
    quality_refinement_weights: Optional[dict[str, float]] = None
    quality_refinement_penalty_mode: str = "additive"
    quality_refinement_affects_ranking: bool = True
    quality_refinement_affects_rendering: bool = False
    candidate_confidence_refinement_enabled: bool = True
    minimum_refined_candidate_confidence: float = 0.10
    candidate_confidence_refinement_weights: Optional[dict[str, float]] = None
    candidate_confidence_penalty_mode: str = "additive"
    candidate_confidence_affects_reel_ranking: bool = True
    candidate_confidence_affects_final_export: bool = True
    non_goal_caption_enabled: bool = True
    non_goal_caption_preset: Optional[str] = None
    non_goal_caption_tone_style_mode: str = "balanced"
    non_goal_copy_aggressiveness: str = "medium"

    # Confidence classification thresholds
    auto_accept_confidence: float = 0.85
    review_confidence: float = 0.65

    # Reporting / matching tolerance
    expected_match_tolerance_seconds: float = 8.0

    def validate(self) -> None:
        if self.score_confirmation_count < 1:
            raise ValueError("score_confirmation_count must be >= 1")
        if self.change_confirmation_count < 1:
            raise ValueError("change_confirmation_count must be >= 1")
        if self.min_stable_duration < 0:
            raise ValueError("min_stable_duration must be >= 0")
        if self.sampling_interval_seconds <= 0:
            raise ValueError("sampling_interval_seconds must be > 0")
        if self.max_null_gap_seconds < 0:
            raise ValueError("max_null_gap_seconds must be >= 0")
        if self.min_pre_change_stable_seconds < 0:
            raise ValueError("min_pre_change_stable_seconds must be >= 0")
        if self.min_post_change_stable_seconds < 0:
            raise ValueError("min_post_change_stable_seconds must be >= 0")
        if self.max_anchor_backtrack_seconds < 0:
            raise ValueError("max_anchor_backtrack_seconds must be >= 0")
        if self.goal_candidate_pre_window_seconds < 0:
            raise ValueError("goal_candidate_pre_window_seconds must be >= 0")
        if self.goal_candidate_post_window_seconds < 0:
            raise ValueError("goal_candidate_post_window_seconds must be >= 0")
        if self.goal_candidate_tight_window_seconds < 0:
            raise ValueError("goal_candidate_tight_window_seconds must be >= 0")
        if self.goal_candidate_variants_per_change < 1:
            raise ValueError("goal_candidate_variants_per_change must be >= 1")
        if self.window_ranking_min_evidence_threshold < 0:
            raise ValueError("window_ranking_min_evidence_threshold must be >= 0")
        if self.window_ranking_shot_change_threshold < 0:
            raise ValueError("window_ranking_shot_change_threshold must be >= 0")
        if self.window_ranking_frame_sample_step <= 0:
            raise ValueError("window_ranking_frame_sample_step must be > 0")
        ranking_weight_sum = (
            self.window_ranking_audio_weight
            + self.window_ranking_score_context_weight
            + self.window_ranking_shot_change_weight
            + self.window_ranking_reaction_weight
        )
        if ranking_weight_sum <= 0:
            raise ValueError("At least one window ranking weight must be > 0")
        if self.window_ranking_tie_break_behavior not in {"higher_context_then_earlier_start", "earlier_start"}:
            raise ValueError("window_ranking_tie_break_behavior must be a supported value")
        dual_weight_sum = (
            self.goal_action_audio_weight
            + self.goal_action_score_context_weight
            + self.goal_action_shot_change_weight
            + self.goal_action_reaction_weight
            + self.goal_action_tight_window_weight
            + self.goal_action_post_confirmation_tail_penalty_weight
            + self.reaction_audio_weight
            + self.reaction_score_context_weight
            + self.reaction_shot_change_weight
            + self.reaction_reaction_weight
            + self.reaction_post_confirmation_bonus_weight
        )
        if dual_weight_sum <= 0:
            raise ValueError("Dual ranking weights must not all be zero")
        if self.action_tightening_step_seconds <= 0:
            raise ValueError("action_tightening_step_seconds must be > 0")
        if self.action_tightening_max_final_clip_length <= 0:
            raise ValueError("action_tightening_max_final_clip_length must be > 0")
        if self.action_tightening_distance_scale_seconds <= 0:
            raise ValueError("action_tightening_distance_scale_seconds must be > 0")
        if self.action_tightening_window_sizes is not None:
            if not self.action_tightening_window_sizes:
                raise ValueError("action_tightening_window_sizes must not be empty when provided")
            if any(size <= 0 for size in self.action_tightening_window_sizes):
                raise ValueError("action_tightening_window_sizes must all be > 0")
        if self.micro_window_step_seconds <= 0:
            raise ValueError("micro_window_step_seconds must be > 0")
        if self.micro_localization_preferred_max_clip_length <= 0:
            raise ValueError("micro_localization_preferred_max_clip_length must be > 0")
        if self.micro_localization_proximity_scale_seconds <= 0:
            raise ValueError("micro_localization_proximity_scale_seconds must be > 0")
        if self.micro_window_sizes is not None:
            if not self.micro_window_sizes:
                raise ValueError("micro_window_sizes must not be empty when provided")
            if any(size <= 0 for size in self.micro_window_sizes):
                raise ValueError("micro_window_sizes must all be > 0")
        if self.reaction_refinement_step_seconds <= 0:
            raise ValueError("reaction_refinement_step_seconds must be > 0")
        if self.reaction_refinement_max_clip_length <= 0:
            raise ValueError("reaction_refinement_max_clip_length must be > 0")
        if self.reaction_refinement_distance_scale_seconds <= 0:
            raise ValueError("reaction_refinement_distance_scale_seconds must be > 0")
        if self.reaction_refinement_aftermath_target_seconds <= 0:
            raise ValueError("reaction_refinement_aftermath_target_seconds must be > 0")
        if self.reaction_refinement_window_sizes is not None:
            if not self.reaction_refinement_window_sizes:
                raise ValueError("reaction_refinement_window_sizes must not be empty when provided")
            if any(size <= 0 for size in self.reaction_refinement_window_sizes):
                raise ValueError("reaction_refinement_window_sizes must all be > 0")
        reaction_weight_sum = (
            self.celebration_audio_weight
            + self.celebration_tail_weight
            + self.celebration_shot_change_weight
            + self.celebration_confirmation_proximity_weight
            + self.aftermath_audio_weight
            + self.aftermath_tail_weight
            + self.aftermath_shot_change_weight
            + self.aftermath_confirmation_distance_weight
        )
        if reaction_weight_sum <= 0:
            raise ValueError("Reaction refinement weights must not all be zero")
        if self.replay_clustering_step_seconds <= 0:
            raise ValueError("replay_clustering_step_seconds must be > 0")
        if self.replay_clustering_shot_change_burst_threshold < 0:
            raise ValueError("replay_clustering_shot_change_burst_threshold must be >= 0")
        if self.replay_clustering_min_score < 0:
            raise ValueError("replay_clustering_min_score must be >= 0")
        if self.replay_clustering_delay_target_seconds <= 0:
            raise ValueError("replay_clustering_delay_target_seconds must be > 0")
        if self.replay_clustering_window_sizes is not None:
            if not self.replay_clustering_window_sizes:
                raise ValueError("replay_clustering_window_sizes must not be empty when provided")
            if any(size <= 0 for size in self.replay_clustering_window_sizes):
                raise ValueError("replay_clustering_window_sizes must all be > 0")
        replay_weight_sum = (
            self.replay_clustering_shot_change_weight
            + self.replay_clustering_cut_cluster_weight
            + self.replay_clustering_delayed_start_weight
            + self.replay_clustering_aftermath_overlap_weight
        )
        if replay_weight_sum <= 0:
            raise ValueError("Replay clustering weights must not all be zero")
        if self.smart_crop_target_width <= 0 or self.smart_crop_target_height <= 0:
            raise ValueError("smart_crop target dimensions must be > 0")
        if not (0.0 <= self.crop_smoothing_factor < 1.0):
            raise ValueError("crop_smoothing_factor must be between 0.0 and < 1.0")
        if not (0.0 <= self.crop_motion_weight <= 1.0):
            raise ValueError("crop_motion_weight must be between 0.0 and 1.0")
        if not (0.0 <= self.crop_center_bias <= 1.0):
            raise ValueError("crop_center_bias must be between 0.0 and 1.0")
        if not (0.0 <= self.smart_crop_motion_focus_weight <= 1.0):
            raise ValueError("smart_crop_motion_focus_weight must be between 0.0 and 1.0")
        if self.smart_crop_max_horizontal_shift_ratio < 0:
            raise ValueError("smart_crop_max_horizontal_shift_ratio must be >= 0")
        if self.smart_crop_motion_threshold < 0:
            raise ValueError("smart_crop_motion_threshold must be >= 0")
        if self.default_caption_preset not in {"white_green_white", "brown_white_brown", "all_white"}:
            raise ValueError("default_caption_preset must be a supported preset")
        if self.caption_preset is not None and self.caption_preset not in {"white_green_white", "brown_white_brown", "all_white"}:
            raise ValueError("caption_preset must be a supported preset when provided")
        if self.caption_position not in {"lower_third", "center"}:
            raise ValueError("caption_position must be a supported value")
        if self.caption_font_scale <= 0:
            raise ValueError("caption_font_scale must be > 0")
        if self.caption_stroke_thickness < 0:
            raise ValueError("caption_stroke_thickness must be >= 0")
        if self.caption_shadow_offset < 0:
            raise ValueError("caption_shadow_offset must be >= 0")
        if self.caption_max_lines < 1:
            raise ValueError("caption_max_lines must be >= 1")
        if self.caption_tone_style_mode not in {"balanced", "hype", "broadcast"}:
            raise ValueError("caption_tone_style_mode must be a supported value")
        if self.caption_max_words_per_line < 1:
            raise ValueError("caption_max_words_per_line must be >= 1")
        if self.preferred_copy_aggressiveness not in {"low", "medium", "high"}:
            raise ValueError("preferred_copy_aggressiveness must be a supported value")
        if self.copy_template_selection_mode not in {"deterministic", "first", "score_first"}:
            raise ValueError("copy_template_selection_mode must be a supported value")
        if self.caption_safe_margin_x < 0 or self.caption_safe_margin_y < 0:
            raise ValueError("caption safe margins must be >= 0")
        if not (0.0 <= self.max_caption_family_repetition_ratio <= 1.0):
            raise ValueError("max_caption_family_repetition_ratio must be between 0 and 1")
        if not (0.0 <= self.caption_repetition_warning_threshold <= 1.0):
            raise ValueError("caption_repetition_warning_threshold must be between 0 and 1")
        if not (0.0 <= self.caption_intelligence_quality_threshold <= 1.0):
            raise ValueError("caption_intelligence_quality_threshold must be between 0 and 1")
        if self.caption_fallback_seed_strategy not in {"candidate_key_event_time", "candidate_key_only", "event_type_time"}:
            raise ValueError("caption_fallback_seed_strategy must be a supported deterministic strategy")
        if self.caption_two_stage_variation_enabled and not self.caption_allow_two_stage_caption:
            raise ValueError("caption_two_stage_variation_enabled requires caption_allow_two_stage_caption")
        if self.enabled_product_types is not None:
            allowed = {"localized_action_clip", "celebration_clip", "replay_like_candidate"}
            invalid = [item for item in self.enabled_product_types if item not in allowed]
            if invalid:
                raise ValueError(f"enabled_product_types contains unsupported values: {invalid}")
        if self.final_delivery_product_types is not None:
            allowed = {"localized_action_clip", "celebration_clip", "replay_like_candidate"}
            invalid = [item for item in self.final_delivery_product_types if item not in allowed]
            if invalid:
                raise ValueError(f"final_delivery_product_types contains unsupported values: {invalid}")
        if not self.final_delivery_dir_name.strip():
            raise ValueError("final_delivery_dir_name must not be empty")
        if self.final_delivery_intermediate_mode not in {"reference", "copy"}:
            raise ValueError("final_delivery_intermediate_mode must be a supported value")
        if self.max_events_to_process < 1:
            raise ValueError("max_events_to_process must be >= 1")
        if self.event_selection_mode not in {"all", "first_n", "specific_indices"}:
            raise ValueError("event_selection_mode must be a supported value")
        if self.specific_event_indices is not None:
            if any(index < 0 for index in self.specific_event_indices):
                raise ValueError("specific_event_indices must all be >= 0")
        if not self.per_event_output_prefix.strip():
            raise ValueError("per_event_output_prefix must not be empty")
        if self.validation_asset_list is not None and not self.validation_asset_list:
            raise ValueError("validation_asset_list must not be empty when provided")
        if self.asset_comparison_mode not in {"baseline_vs_rest", "ordered_list"}:
            raise ValueError("asset_comparison_mode must be a supported value")
        if not (0.0 <= self.review_confidence_threshold <= self.medium_confidence_threshold <= self.high_confidence_threshold <= 1.0):
            raise ValueError("confidence thresholds must satisfy 0 <= review <= medium <= high <= 1")
        confidence_weight_sum = (
            self.confidence_score_change_weight
            + self.confidence_action_weight
            + self.confidence_reaction_weight
            + self.confidence_replay_weight
        )
        if confidence_weight_sum <= 0:
            raise ValueError("confidence weights must not all be zero")
        if self.confidence_blocker_penalty_per_issue < 0 or self.confidence_reaction_collapse_penalty < 0:
            raise ValueError("confidence penalties must be >= 0")
        if not self.render_status_rendered_label.strip() or not self.render_status_skipped_label.strip():
            raise ValueError("render status labels must not be empty")
        if self.review_queue_asset_limit < 1:
            raise ValueError("review_queue_asset_limit must be >= 1")
        if self.review_queue_event_limit < 1:
            raise ValueError("review_queue_event_limit must be >= 1")
        if not (0.0 <= self.review_session_high_confidence_threshold <= 1.0):
            raise ValueError("review_session_high_confidence_threshold must be between 0 and 1")
        if not (0.0 <= self.review_session_low_confidence_threshold <= 1.0):
            raise ValueError("review_session_low_confidence_threshold must be between 0 and 1")
        if self.review_session_max_actions_per_run < 1:
            raise ValueError("review_session_max_actions_per_run must be >= 1")
        if self.max_review_session_history_entries < 0:
            raise ValueError("max_review_session_history_entries must be >= 0")
        if not self.default_reviewer_id.strip():
            raise ValueError("default_reviewer_id must not be empty")
        if self.max_review_action_log_entries < 0:
            raise ValueError("max_review_action_log_entries must be >= 0")
        if self.review_time_mode not in {"generated_iso", "fixed_for_tests"}:
            raise ValueError("review_time_mode must be one of: generated_iso, fixed_for_tests")
        if self.max_review_conflict_log_entries < 0:
            raise ValueError("max_review_conflict_log_entries must be >= 0")
        if self.review_soft_lock_duration_minutes < 1:
            raise ValueError("review_soft_lock_duration_minutes must be >= 1")
        if self.max_review_assignment_log_entries < 0:
            raise ValueError("max_review_assignment_log_entries must be >= 0")
        if self.max_saved_filters_per_reviewer < 1:
            raise ValueError("max_saved_filters_per_reviewer must be >= 1")
        if self.max_reviewer_inbox_entries < 0:
            raise ValueError("max_reviewer_inbox_entries must be >= 0")
        if self.max_annotation_tags_per_reel < 1:
            raise ValueError("max_annotation_tags_per_reel must be >= 1")
        if self.max_annotation_summary_length < 50:
            raise ValueError("max_annotation_summary_length must be >= 50")
        if self.max_evidence_points_per_card < 1:
            raise ValueError("max_evidence_points_per_card must be >= 1")
        if self.max_risk_points_per_card < 1:
            raise ValueError("max_risk_points_per_card must be >= 1")
        if not (0.0 <= self.high_confidence_override_suggestion_threshold <= 1.0):
            raise ValueError("high_confidence_override_suggestion_threshold must be between 0 and 1")
        if not (0.0 <= self.low_confidence_exclusion_suggestion_threshold <= 1.0):
            raise ValueError("low_confidence_exclusion_suggestion_threshold must be between 0 and 1")
        if self.max_override_suggestions_per_run < 0:
            raise ValueError("max_override_suggestions_per_run must be >= 0")
        if self.max_smart_filters_per_run < 0:
            raise ValueError("max_smart_filters_per_run must be >= 0")
        if self.max_boosted_queue_entries < 0:
            raise ValueError("max_boosted_queue_entries must be >= 0")
        if self.reviewer_workload_very_high_threshold < 0:
            raise ValueError("reviewer_workload_very_high_threshold must be >= 0")
        if self.reviewer_workload_high_threshold < 0:
            raise ValueError("reviewer_workload_high_threshold must be >= 0")
        if self.reviewer_workload_medium_threshold < 0:
            raise ValueError("reviewer_workload_medium_threshold must be >= 0")
        if self.reviewer_workload_low_threshold < 0:
            raise ValueError("reviewer_workload_low_threshold must be >= 0")
        if self.max_assignment_suggestions_per_run < 0:
            raise ValueError("max_assignment_suggestions_per_run must be >= 0")
        if self.max_conflict_entries_per_run < 0:
            raise ValueError("max_conflict_entries_per_run must be >= 0")
        if self.conflict_surface_repeated_mutation_threshold < 1:
            raise ValueError("conflict_surface_repeated_mutation_threshold must be >= 1")
        if not (0.0 <= self.reviewer_high_confidence_threshold <= 1.0):
            raise ValueError("reviewer_high_confidence_threshold must be between 0 and 1")
        if not (0.0 <= self.reviewer_low_confidence_threshold <= 1.0):
            raise ValueError("reviewer_low_confidence_threshold must be between 0 and 1")
        if not (0.0 <= self.reviewer_override_rate_high_threshold <= 1.0):
            raise ValueError("reviewer_override_rate_high_threshold must be between 0 and 1")
        if not (0.0 <= self.reviewer_rejection_rate_high_threshold <= 1.0):
            raise ValueError("reviewer_rejection_rate_high_threshold must be between 0 and 1")
        if not (0.0 <= self.reviewer_confirmation_rate_strong_threshold <= 1.0):
            raise ValueError("reviewer_confirmation_rate_strong_threshold must be between 0 and 1")
        if not (0.0 <= self.reviewer_consistency_low_threshold <= 1.0):
            raise ValueError("reviewer_consistency_low_threshold must be between 0 and 1")
        if self.minimum_events_for_reviewer_profile < 1:
            raise ValueError("minimum_events_for_reviewer_profile must be >= 1")
        if self.minimum_pattern_group_size_for_consistency < 2:
            raise ValueError("minimum_pattern_group_size_for_consistency must be >= 2")
        if self.max_reviewer_pattern_insights_per_run < 0:
            raise ValueError("max_reviewer_pattern_insights_per_run must be >= 0")
        fit_weights = [
            self.reviewer_fit_workload_weight,
            self.reviewer_fit_consistency_weight,
            self.reviewer_fit_continuity_weight,
            self.reviewer_fit_behavior_weight,
            self.reviewer_fit_annotation_affinity_weight,
            self.reviewer_fit_conflict_penalty_weight,
        ]
        if not all(0.0 <= w <= 1.0 for w in fit_weights):
            raise ValueError("all reviewer_fit weights must be between 0 and 1")
        if sum(fit_weights) <= 0:
            raise ValueError("sum of reviewer_fit weights must be > 0")
        if not (0.0 <= self.minimum_reviewer_fit_score <= 1.0):
            raise ValueError("minimum_reviewer_fit_score must be between 0 and 1")
        if not (0.0 <= self.minimum_recommendation_confidence <= 1.0):
            raise ValueError("minimum_recommendation_confidence must be between 0 and 1")
        if self.max_reviewer_recommendations_per_run < 0:
            raise ValueError("max_reviewer_recommendations_per_run must be >= 0")
        if self.max_adaptive_review_routes_per_run < 0:
            raise ValueError("max_adaptive_review_routes_per_run must be >= 0")
        if self.max_reviewer_action_recommendations_per_run < 0:
            raise ValueError("max_reviewer_action_recommendations_per_run must be >= 0")
        if self.max_review_session_plans_per_run < 0:
            raise ValueError("max_review_session_plans_per_run must be >= 0")
        if self.max_review_session_plan_actions < 1:
            raise ValueError("max_review_session_plan_actions must be >= 1")
        if self.max_review_session_plan_presets_per_run < 0:
            raise ValueError("max_review_session_plan_presets_per_run must be >= 0")
        if not (0.0 <= self.high_confidence_fast_path_threshold <= 1.0):
            raise ValueError("high_confidence_fast_path_threshold must be between 0 and 1")
        if not (0.0 <= self.low_confidence_cleanup_threshold <= 1.0):
            raise ValueError("low_confidence_cleanup_threshold must be between 0 and 1")
        if not (0.0 <= self.material_change_manual_review_threshold <= 1.0):
            raise ValueError("material_change_manual_review_threshold must be between 0 and 1")
        if self.expiring_claim_minutes_threshold < 0:
            raise ValueError("expiring_claim_minutes_threshold must be >= 0")
        if self.review_plan_execution_default_mode not in {"dry_run_only", "safe_apply", "safe_apply_with_preview"}:
            raise ValueError("review_plan_execution_default_mode must be one of: dry_run_only, safe_apply, safe_apply_with_preview")
        if self.max_review_plan_actions_per_execution < 1:
            raise ValueError("max_review_plan_actions_per_execution must be >= 1")
        if self.max_review_plan_preview_entries < 1:
            raise ValueError("max_review_plan_preview_entries must be >= 1")
        if self.review_execution_console_default_confirmation_mode not in {"full", "partial"}:
            raise ValueError("review_execution_console_default_confirmation_mode must be one of: full, partial")
        if self.max_execution_console_actions < 1:
            raise ValueError("max_execution_console_actions must be >= 1")
        if self.max_execution_checklist_items < 1:
            raise ValueError("max_execution_checklist_items must be >= 1")
        if self.max_execution_receipt_actions < 1:
            raise ValueError("max_execution_receipt_actions must be >= 1")
        if self.max_receipt_execution_actions < 1:
            raise ValueError("max_receipt_execution_actions must be >= 1")
        if self.rollback_max_mutations_per_execution < 1:
            raise ValueError("rollback_max_mutations_per_execution must be >= 1")
        if self.max_receipt_rollback_targets < 0:
            raise ValueError("max_receipt_rollback_targets must be >= 0")
        if not self.rollback_restore_assignment_state and not self.rollback_restore_review_state:
            raise ValueError("at least one of rollback_restore_assignment_state or rollback_restore_review_state must be True")
        if self.max_review_state_diff_candidates < 0:
            raise ValueError("max_review_state_diff_candidates must be >= 0")
        if self.max_review_outcome_diff_entries < 0:
            raise ValueError("max_review_outcome_diff_entries must be >= 0")
        if not (self.include_annotation_changes_in_outcome_tracking
                or self.include_assignment_changes_in_outcome_tracking
                or self.include_export_membership_changes_in_outcome_tracking):
            raise ValueError("at least one include_*_outcome_tracking flag must be True")
        if self.max_unified_audit_events < 0:
            raise ValueError("max_unified_audit_events must be >= 0")
        if self.max_audit_events_per_candidate < 0:
            raise ValueError("max_audit_events_per_candidate must be >= 0")
        if self.max_audit_events_per_reviewer < 0:
            raise ValueError("max_audit_events_per_reviewer must be >= 0")
        if not (self.include_outcome_events_in_timeline
                or self.include_review_action_events_in_timeline
                or self.include_session_events_in_timeline
                or self.include_execution_events_in_timeline
                or self.include_rollback_events_in_timeline):
            raise ValueError("at least one include_*_in_timeline flag must be True")
        if self.max_operator_alerts < 0:
            raise ValueError("max_operator_alerts must be >= 0")
        if self.max_operator_attention_candidates < 0:
            raise ValueError("max_operator_attention_candidates must be >= 0")
        if self.max_operator_boosted_candidates < 0:
            raise ValueError("max_operator_boosted_candidates must be >= 0")
        if self.pending_review_alert_threshold < 0:
            raise ValueError("pending_review_alert_threshold must be >= 0")
        if self.conflict_alert_threshold < 0:
            raise ValueError("conflict_alert_threshold must be >= 0")
        if self.very_high_workload_alert_threshold < 0:
            raise ValueError("very_high_workload_alert_threshold must be >= 0")
        if self.safe_actions_ready_alert_threshold < 0:
            raise ValueError("safe_actions_ready_alert_threshold must be >= 0")
        if not self.ui_contract_version:
            raise ValueError("ui_contract_version must not be empty")
        if self.max_dashboard_attention_cards < 0:
            raise ValueError("max_dashboard_attention_cards must be >= 0")
        if self.max_dashboard_boosted_cards < 0:
            raise ValueError("max_dashboard_boosted_cards must be >= 0")
        if self.max_review_queue_cards < 0:
            raise ValueError("max_review_queue_cards must be >= 0")
        if self.max_reviewer_inbox_cards < 0:
            raise ValueError("max_reviewer_inbox_cards must be >= 0")
        if self.max_reel_detail_entries < 0:
            raise ValueError("max_reel_detail_entries must be >= 0")
        if self.max_execution_console_cards < 0:
            raise ValueError("max_execution_console_cards must be >= 0")
        if self.max_session_plan_cards < 0:
            raise ValueError("max_session_plan_cards must be >= 0")
        if self.max_audit_timeline_cards < 0:
            raise ValueError("max_audit_timeline_cards must be >= 0")
        if not self.ui_action_contract_version:
            raise ValueError("ui_action_contract_version must not be empty")
        if self.max_ui_confirmation_decisions < 0:
            raise ValueError("max_ui_confirmation_decisions must be >= 0")
        if self.max_ui_annotation_tags_per_update < 0:
            raise ValueError("max_ui_annotation_tags_per_update must be >= 0")
        if self.max_ui_client_context_fields < 0:
            raise ValueError("max_ui_client_context_fields must be >= 0")
        if not self.api_facade_version:
            raise ValueError("api_facade_version must not be empty")
        if not self.api_facade_contract_version:
            raise ValueError("api_facade_contract_version must not be empty")
        if self.max_api_routes < 0:
            raise ValueError("max_api_routes must be >= 0")
        if self.max_api_response_errors < 0:
            raise ValueError("max_api_response_errors must be >= 0")
        if self.max_preview_windows_per_review_event < 1:
            raise ValueError("max_preview_windows_per_review_event must be >= 1")
        if self.review_packet_mode not in {"compact", "full"}:
            raise ValueError("review_packet_mode must be one of: compact, full")
        if self.review_decision_mode not in {"config_overrides"}:
            raise ValueError("review_decision_mode must be one of: config_overrides")
        if self.default_review_decision_status not in {"unresolved", "approved_for_render", "remain_review_only", "rejected_after_review"}:
            raise ValueError("default_review_decision_status must be a supported review state")
        if self.promotion_output_naming_behavior not in {"asset_event_prefixed"}:
            raise ValueError("promotion_output_naming_behavior must be one of: asset_event_prefixed")
        if self.review_promoted_enabled_product_types is not None:
            allowed = {"localized_action_clip", "celebration_clip", "replay_like_candidate"}
            invalid = [item for item in self.review_promoted_enabled_product_types if item not in allowed]
            if invalid:
                raise ValueError(f"review_promoted_enabled_product_types contains unsupported values: {invalid}")
        if self.review_promoted_caption_preset is not None and self.review_promoted_caption_preset not in {"white_green_white", "brown_white_brown", "all_white"}:
            raise ValueError("review_promoted_caption_preset must be a supported preset when provided")
        if self.review_promoted_clip_length_bias not in {"shorter", "balanced", "longer"}:
            raise ValueError("review_promoted_clip_length_bias must be one of: shorter, balanced, longer")
        if self.review_promoted_caption_tone_style_mode not in {"balanced", "hype", "broadcast"}:
            raise ValueError("review_promoted_caption_tone_style_mode must be a supported value")
        if self.trust_label_mode not in {"explicit"}:
            raise ValueError("trust_label_mode must be one of: explicit")
        if self.trust_label_location_mode not in {"folders", "filenames", "folders_and_filenames"}:
            raise ValueError("trust_label_location_mode must be one of: folders, filenames, folders_and_filenames")
        if "{original_name}" not in self.trusted_output_naming_pattern:
            raise ValueError("trusted_output_naming_pattern must include {original_name}")
        if "{original_name}" not in self.review_promoted_output_naming_pattern:
            raise ValueError("review_promoted_output_naming_pattern must include {original_name}")
        # Ball tracking validations
        if self.ball_candidate_min_area < 0:
            raise ValueError("ball_candidate_min_area must be >= 0")
        if self.ball_candidate_max_area < 0:
            raise ValueError("ball_candidate_max_area must be >= 0")
        if not (0.0 <= self.ball_candidate_min_circularity <= 1.0):
            raise ValueError("ball_candidate_min_circularity must be in [0,1]")
        if not (0.0 <= self.ball_tracking_min_confidence <= 1.0):
            raise ValueError("ball_tracking_min_confidence must be in [0,1]")
        if self.ball_tracking_max_frame_jump <= 0:
            raise ValueError("ball_tracking_max_frame_jump must be > 0")
        if self.ball_tracking_max_pixel_jump <= 0:
            raise ValueError("ball_tracking_max_pixel_jump must be > 0")
        if self.ball_tracking_min_track_length < 1:
            raise ValueError("ball_tracking_min_track_length must be >= 1")

        # FI-10: Ball Tracking Upgrade validation
        if not isinstance(self.ball_tracking_upgrade_enabled, bool):
            raise ValueError("ball_tracking_upgrade_enabled must be a boolean")
        if self.temporal_smoothing_window < 1:
            raise ValueError("temporal_smoothing_window must be >= 1")
        if not (0.0 <= self.temporal_smoothing_strength <= 1.0):
            raise ValueError("temporal_smoothing_strength must be in [0,1]")
        if self.max_interpolation_gap < 0:
            raise ValueError("max_interpolation_gap must be >= 0")
        if self.max_carry_forward_gap < 0:
            raise ValueError("max_carry_forward_gap must be >= 0")
        if self.max_plausible_jump_distance <= 0:
            raise ValueError("max_plausible_jump_distance must be > 0")
        if not (0.0 <= self.noise_rejection_threshold <= 1.0):
            raise ValueError("noise_rejection_threshold must be in [0,1]")
        if not (0.0 <= self.action_center_reliability_threshold <= 1.0):
            raise ValueError("action_center_reliability_threshold must be in [0,1]")
        if not (0.0 <= self.strong_upgraded_ball_track_threshold <= 1.0):
            raise ValueError("strong_upgraded_ball_track_threshold must be in [0,1]")
        if not (0.0 <= self.moderate_upgraded_ball_track_threshold <= 1.0):
            raise ValueError("moderate_upgraded_ball_track_threshold must be in [0,1]")
        if not (0.0 <= self.weak_upgraded_ball_track_threshold <= 1.0):
            raise ValueError("weak_upgraded_ball_track_threshold must be in [0,1]")
        if self.strong_upgraded_ball_track_threshold < self.moderate_upgraded_ball_track_threshold:
            raise ValueError("strong_upgraded threshold must be >= moderate threshold")
        if self.moderate_upgraded_ball_track_threshold < self.weak_upgraded_ball_track_threshold:
            raise ValueError("moderate_upgraded threshold must be >= weak threshold")

        # FI-11: Event Typing validation
        if not isinstance(self.event_typing_inference_enabled, bool):
            raise ValueError("event_typing_inference_enabled must be a boolean")
        for pname in ("event_typing_missing_ball_penalty_max", "event_typing_weak_open_play_penalty_max",
                       "event_typing_weak_terminal_penalty_max", "event_typing_fake_aftermath_penalty_max",
                       "event_typing_chaotic_non_action_penalty_max"):
            v = getattr(self, pname)
            if not (0.0 <= v <= 1.0): raise ValueError(f"{pname} must be in [0,1]")
        if not isinstance(self.event_typing_affects_candidate_confidence, bool):
            raise ValueError("event_typing_affects_candidate_confidence must be a boolean")
        if not (0.0 <= self.event_type_adjustment_max_boost <= 1.0):
            raise ValueError("event_type_adjustment_max_boost must be in [0,1]")
        if not (0.0 <= self.event_type_adjustment_max_penalty <= 1.0):
            raise ValueError("event_type_adjustment_max_penalty must be in [0,1]")

        # FI-12: Highlight Packaging validation
        if not isinstance(self.highlight_packaging_enabled, bool):
            raise ValueError("highlight_packaging_enabled must be a boolean")
        if self.highlight_packaging_min_duration < 1.0:
            raise ValueError("highlight_packaging_min_duration must be >= 1.0")
        if self.highlight_packaging_max_duration <= self.highlight_packaging_min_duration:
            raise ValueError("highlight_packaging_max_duration must be > min_duration")
        if not (0.0 <= self.highlight_packaging_peak_center_ratio <= 1.0):
            raise ValueError("highlight_packaging_peak_center_ratio must be in [0,1]")
        if not (0.0 <= self.highlight_packaging_dead_air_threshold <= 1.0):
            raise ValueError("highlight_packaging_dead_air_threshold must be in [0,1]")
        if self.highlight_packaging_peak_edge_threshold < 0.5:
            raise ValueError("highlight_packaging_peak_edge_threshold must be >= 0.5")
        if not isinstance(self.packaging_affects_candidate_confidence, bool):
            raise ValueError("packaging_affects_candidate_confidence must be a boolean")
        if not (0.0 <= self.packaging_adjustment_max_boost <= 1.0):
            raise ValueError("packaging_adjustment_max_boost must be in [0,1]")
        if not (0.0 <= self.packaging_adjustment_max_penalty <= 1.0):
            raise ValueError("packaging_adjustment_max_penalty must be in [0,1]")

        # FI-3: Key moment detection validation
        if not isinstance(self.key_moment_detection_enabled, bool):
            raise ValueError("key_moment_detection_enabled must be a boolean")
        if not (0.0 <= self.minimum_key_moment_score <= 1.0):
            raise ValueError("minimum_key_moment_score must be in [0,1]")
        if not (0.0 <= self.strong_key_moment_threshold <= 1.0):
            raise ValueError("strong_key_moment_threshold must be in [0,1]")
        if not (0.0 <= self.moderate_key_moment_threshold <= 1.0):
            raise ValueError("moderate_key_moment_threshold must be in [0,1]")
        if self.strong_key_moment_threshold < self.moderate_key_moment_threshold:
            raise ValueError("strong_key_moment_threshold must be >= moderate_key_moment_threshold")
        if self.moderate_key_moment_threshold < self.minimum_key_moment_score:
            raise ValueError("moderate_key_moment_threshold must be >= minimum_key_moment_score")

        fi3_weights = [
            self.key_moment_ball_velocity_weight,
            self.key_moment_direction_change_weight,
            self.key_moment_payoff_proximity_weight,
            self.key_moment_reaction_weight,
            self.key_moment_replay_proximity_weight,
            self.key_moment_buildup_shape_weight,
            self.key_moment_box_proximity_proxy_weight,
            self.key_moment_audio_reaction_weight,
        ]
        for w in fi3_weights:
            if not (0.0 <= w <= 1.0):
                raise ValueError("key_moment weights must be in [0,1]")
        if sum(fi3_weights) <= 0:
            raise ValueError("key_moment positive weights must not all be zero")

        if not (0.0 <= self.key_moment_missing_ball_penalty_max <= 1.0):
            raise ValueError("key_moment_missing_ball_penalty_max must be in [0,1]")
        if not (0.0 <= self.key_moment_low_support_penalty_max <= 1.0):
            raise ValueError("key_moment_low_support_penalty_max must be in [0,1]")

        if not isinstance(self.candidate_key_moment_support_enabled, bool):
            raise ValueError("candidate_key_moment_support_enabled must be a boolean")
        if not (0.0 <= self.candidate_key_moment_support_boost_max <= 1.0):
            raise ValueError("candidate_key_moment_support_boost_max must be in [0,1]")
        if not (0.0 <= self.candidate_key_moment_support_penalty_max <= 1.0):
            raise ValueError("candidate_key_moment_support_penalty_max must be in [0,1]")

        if not isinstance(self.key_moment_affects_event_quality, bool):
            raise ValueError("key_moment_affects_event_quality must be a boolean")
        if not isinstance(self.key_moment_affects_candidate_confidence, bool):
            raise ValueError("key_moment_affects_candidate_confidence must be a boolean")
        if not isinstance(self.key_moment_affects_reel_ranking, bool):
            raise ValueError("key_moment_affects_reel_ranking must be a boolean")
        if not isinstance(self.key_moment_affects_final_export, bool):
            raise ValueError("key_moment_affects_final_export must be a boolean")

        # FI-4: Attacking phase inference validation
        if not isinstance(self.attacking_phase_inference_enabled, bool):
            raise ValueError("attacking_phase_inference_enabled must be a boolean")
        if not isinstance(self.attacking_phase_affects_event_quality, bool):
            raise ValueError("attacking_phase_affects_event_quality must be a boolean")
        if not isinstance(self.attacking_phase_affects_candidate_confidence, bool):
            raise ValueError("attacking_phase_affects_candidate_confidence must be a boolean")

        if not (0.0 <= self.clear_attacking_phase_threshold <= 1.0):
            raise ValueError("clear_attacking_phase_threshold must be in [0,1]")
        if not (0.0 <= self.developing_attack_threshold <= 1.0):
            raise ValueError("developing_attack_threshold must be in [0,1]")
        if not (0.0 <= self.transition_attack_threshold <= 1.0):
            raise ValueError("transition_attack_threshold must be in [0,1]")
        if not (0.0 <= self.low_danger_possession_threshold <= 1.0):
            raise ValueError("low_danger_possession_threshold must be in [0,1]")
        if self.clear_attacking_phase_threshold < self.developing_attack_threshold:
            raise ValueError("clear_attacking_phase_threshold must be >= developing_attack_threshold")
        if self.developing_attack_threshold < self.low_danger_possession_threshold:
            raise ValueError("developing_attack_threshold must be >= low_danger_possession_threshold")

        if not (0.0 <= self.attacking_phase_max_boost <= 1.0):
            raise ValueError("attacking_phase_max_boost must be in [0,1]")
        if not (0.0 <= self.attacking_phase_max_penalty <= 1.0):
            raise ValueError("attacking_phase_max_penalty must be in [0,1]")
        if not (0.0 <= self.minimum_attacking_support_for_positive_adjustment <= 1.0):
            raise ValueError("minimum_attacking_support_for_positive_adjustment must be in [0,1]")
        if not (0.0 <= self.minimum_attacking_support_for_neutral_adjustment <= 1.0):
            raise ValueError("minimum_attacking_support_for_neutral_adjustment must be in [0,1]")

        fi4_weights = [
            self.attacking_forward_progress_weight,
            self.attacking_danger_zone_weight,
            self.attacking_continuity_weight,
            self.attacking_transition_weight,
            self.attacking_pressure_weight,
            self.attacking_ball_control_weight,
            self.attacking_reaction_support_weight,
        ]
        for w in fi4_weights:
            if not (0.0 <= w <= 1.0):
                raise ValueError("attacking phase weights must be in [0,1]")
        if sum(fi4_weights) <= 0:
            raise ValueError("attacking phase positive weights must not all be zero")

        if not (0.0 <= self.attacking_missing_ball_penalty_max <= 1.0):
            raise ValueError("attacking_missing_ball_penalty_max must be in [0,1]")
        if not (0.0 <= self.attacking_low_danger_penalty_max <= 1.0):
            raise ValueError("attacking_low_danger_penalty_max must be in [0,1]")
        if not (0.0 <= self.attacking_erratic_penalty_max <= 1.0):
            raise ValueError("attacking_erratic_penalty_max must be in [0,1]")

        # FI-5: Decisive action inference validation
        if not isinstance(self.decisive_action_inference_enabled, bool):
            raise ValueError("decisive_action_inference_enabled must be a boolean")

        if not (0.0 <= self.clear_decisive_action_threshold <= 1.0):
            raise ValueError("clear_decisive_action_threshold must be in [0,1]")
        if not (0.0 <= self.likely_decisive_action_threshold <= 1.0):
            raise ValueError("likely_decisive_action_threshold must be in [0,1]")
        if not (0.0 <= self.possible_decisive_action_threshold <= 1.0):
            raise ValueError("possible_decisive_action_threshold must be in [0,1]")
        if not (0.0 <= self.attack_without_clear_resolution_threshold <= 1.0):
            raise ValueError("attack_without_clear_resolution_threshold must be in [0,1]")
        if self.clear_decisive_action_threshold < self.likely_decisive_action_threshold:
            raise ValueError("clear_decisive_action_threshold must be >= likely_decisive_action_threshold")
        if self.likely_decisive_action_threshold < self.possible_decisive_action_threshold:
            raise ValueError("likely_decisive_action_threshold must be >= possible_decisive_action_threshold")
        if self.possible_decisive_action_threshold < self.attack_without_clear_resolution_threshold:
            raise ValueError("possible_decisive_action_threshold must be >= attack_without_clear_resolution_threshold")

        if not (0.0 <= self.terminal_ball_speed_weight <= 1.0):
            raise ValueError("terminal_ball_speed_weight must be in [0,1]")
        if not (0.0 <= self.terminal_direction_change_weight <= 1.0):
            raise ValueError("terminal_direction_change_weight must be in [0,1]")
        if not (0.0 <= self.payoff_resolution_weight <= 1.0):
            raise ValueError("payoff_resolution_weight must be in [0,1]")
        if not (0.0 <= self.danger_peak_weight <= 1.0):
            raise ValueError("danger_peak_weight must be in [0,1]")
        if not (0.0 <= self.reaction_confirmation_weight <= 1.0):
            raise ValueError("reaction_confirmation_weight must be in [0,1]")
        if not (0.0 <= self.replay_confirmation_weight <= 1.0):
            raise ValueError("replay_confirmation_weight must be in [0,1]")
        if not (0.0 <= self.attack_resolution_weight <= 1.0):
            raise ValueError("attack_resolution_weight must be in [0,1]")

        fi5_weights = [
            self.terminal_ball_speed_weight,
            self.terminal_direction_change_weight,
            self.payoff_resolution_weight,
            self.danger_peak_weight,
            self.reaction_confirmation_weight,
            self.replay_confirmation_weight,
            self.attack_resolution_weight,
        ]
        if sum(fi5_weights) <= 0:
            raise ValueError("decisive action positive weights must not all be zero")

        if not (0.0 <= self.decisive_missing_ball_penalty_max <= 1.0):
            raise ValueError("decisive_missing_ball_penalty_max must be in [0,1]")
        if not (0.0 <= self.decisive_low_attack_context_penalty_max <= 1.0):
            raise ValueError("decisive_low_attack_context_penalty_max must be in [0,1]")
        if not (0.0 <= self.decisive_weak_reaction_penalty_max <= 1.0):
            raise ValueError("decisive_weak_reaction_penalty_max must be in [0,1]")

        if not isinstance(self.candidate_decisive_support_enabled, bool):
            raise ValueError("candidate_decisive_support_enabled must be a boolean")
        if not (0.0 <= self.decisive_confidence_adjustment_max_boost <= 1.0):
            raise ValueError("decisive_confidence_adjustment_max_boost must be in [0,1]")
        if not (0.0 <= self.decisive_confidence_adjustment_max_penalty <= 1.0):
            raise ValueError("decisive_confidence_adjustment_max_penalty must be in [0,1]")
        if not (0.0 <= self.minimum_decisive_support_for_positive_adjustment <= 1.0):
            raise ValueError("minimum_decisive_support_for_positive_adjustment must be in [0,1]")
        if not (0.0 <= self.minimum_decisive_support_for_confidence_neutral <= 1.0):
            raise ValueError("minimum_decisive_support_for_confidence_neutral must be in [0,1]")

        if not isinstance(self.decisive_action_affects_event_quality, bool):
            raise ValueError("decisive_action_affects_event_quality must be a boolean")
        if not isinstance(self.decisive_action_affects_candidate_confidence, bool):
            raise ValueError("decisive_action_affects_candidate_confidence must be a boolean")
        if not isinstance(self.decisive_action_affects_reel_ranking, bool):
            raise ValueError("decisive_action_affects_reel_ranking must be a boolean")
        if not isinstance(self.decisive_action_affects_final_export, bool):
            raise ValueError("decisive_action_affects_final_export must be a boolean")

        # FI-6: Terminal outcome typing validation
        if not isinstance(self.terminal_outcome_typing_enabled, bool):
            raise ValueError("terminal_outcome_typing_enabled must be a boolean")
        if not (0.0 <= self.clear_terminal_outcome_threshold <= 1.0):
            raise ValueError("clear_terminal_outcome_threshold must be in [0,1]")
        if not (0.0 <= self.likely_terminal_outcome_threshold <= 1.0):
            raise ValueError("likely_terminal_outcome_threshold must be in [0,1]")
        if not (0.0 <= self.possible_terminal_outcome_threshold <= 1.0):
            raise ValueError("possible_terminal_outcome_threshold must be in [0,1]")
        if self.clear_terminal_outcome_threshold < self.likely_terminal_outcome_threshold:
            raise ValueError("clear_terminal_outcome_threshold must be >= likely_terminal_outcome_threshold")
        if self.likely_terminal_outcome_threshold < self.possible_terminal_outcome_threshold:
            raise ValueError("likely_terminal_outcome_threshold must be >= possible_terminal_outcome_threshold")
        if not (0.0 <= self.terminal_missing_ball_penalty_max <= 1.0):
            raise ValueError("terminal_missing_ball_penalty_max must be in [0,1]")
        if not (0.0 <= self.terminal_low_attack_context_penalty_max <= 1.0):
            raise ValueError("terminal_low_attack_context_penalty_max must be in [0,1]")
        if not (0.0 <= self.terminal_low_resolution_penalty_max <= 1.0):
            raise ValueError("terminal_low_resolution_penalty_max must be in [0,1]")
        if not (0.0 <= self.terminal_chaotic_non_terminal_penalty_max <= 1.0):
            raise ValueError("terminal_chaotic_non_terminal_penalty_max must be in [0,1]")
        if not isinstance(self.terminal_outcome_affects_candidate_confidence, bool):
            raise ValueError("terminal_outcome_affects_candidate_confidence must be a boolean")
        if not (0.0 <= self.terminal_outcome_adjustment_max_boost <= 1.0):
            raise ValueError("terminal_outcome_adjustment_max_boost must be in [0,1]")
        if not (0.0 <= self.terminal_outcome_adjustment_max_penalty <= 1.0):
            raise ValueError("terminal_outcome_adjustment_max_penalty must be in [0,1]")

        # FI-7: Broadcast payoff confirmation validation
        if not isinstance(self.broadcast_payoff_confirmation_enabled, bool):
            raise ValueError("broadcast_payoff_confirmation_enabled must be a boolean")
        if not (0.0 <= self.strong_broadcast_payoff_confirmation_threshold <= 1.0):
            raise ValueError("strong_broadcast_payoff_confirmation_threshold must be in [0,1]")
        if not (0.0 <= self.moderate_broadcast_payoff_confirmation_threshold <= 1.0):
            raise ValueError("moderate_broadcast_payoff_confirmation_threshold must be in [0,1]")
        if not (0.0 <= self.weak_broadcast_payoff_confirmation_threshold <= 1.0):
            raise ValueError("weak_broadcast_payoff_confirmation_threshold must be in [0,1]")
        if self.strong_broadcast_payoff_confirmation_threshold < self.moderate_broadcast_payoff_confirmation_threshold:
            raise ValueError("strong_broadcast_payoff_confirmation_threshold must be >= moderate threshold")
        if self.moderate_broadcast_payoff_confirmation_threshold < self.weak_broadcast_payoff_confirmation_threshold:
            raise ValueError("moderate_broadcast_payoff_confirmation_threshold must be >= weak threshold")
        fi7_weights = [
            self.broadcast_payoff_post_event_reaction_weight, self.broadcast_payoff_replay_followthrough_weight,
            self.broadcast_payoff_aftermath_linger_weight, self.broadcast_payoff_terminal_to_payoff_alignment_weight,
            self.broadcast_payoff_danger_aftermath_confirmation_weight, self.broadcast_payoff_audio_shape_confirmation_weight,
            self.broadcast_payoff_aftermath_consistency_weight]
        for w in fi7_weights:
            if not (0.0 <= w <= 1.0): raise ValueError("broadcast_payoff weights must be in [0,1]")
        if sum(fi7_weights) <= 0: raise ValueError("broadcast_payoff positive weights must not all be zero")
        for pname in ("broadcast_payoff_no_reaction_penalty_max", "broadcast_payoff_no_replay_penalty_max",
                       "broadcast_payoff_weak_terminal_outcome_penalty_max", "broadcast_payoff_abrupt_reset_penalty_max"):
            v = getattr(self, pname)
            if not (0.0 <= v <= 1.0): raise ValueError(f"{pname} must be in [0,1]")
        if not (0.0 <= self.broadcast_payoff_shot_like_replay_expectation_multiplier <= 3.0):
            raise ValueError("broadcast_payoff_shot_like_replay_expectation_multiplier must be in [0,3]")
        if not (0.0 <= self.broadcast_payoff_scramble_replay_expectation_multiplier <= 3.0):
            raise ValueError("broadcast_payoff_scramble_replay_expectation_multiplier must be in [0,3]")
        if not isinstance(self.broadcast_payoff_affects_candidate_confidence, bool):
            raise ValueError("broadcast_payoff_affects_candidate_confidence must be a boolean")
        if not (0.0 <= self.broadcast_payoff_adjustment_max_boost <= 1.0):
            raise ValueError("broadcast_payoff_adjustment_max_boost must be in [0,1]")
        if not (0.0 <= self.broadcast_payoff_adjustment_max_penalty <= 1.0):
            raise ValueError("broadcast_payoff_adjustment_max_penalty must be in [0,1]")

        # FI-8: Scoreboard / Broadcast State Confirmation validation
        if not isinstance(self.scoreboard_confirmation_enabled, bool):
            raise ValueError("scoreboard_confirmation_enabled must be a boolean")
        if not (0.0 <= self.strong_scoreboard_confirmation_threshold <= 1.0):
            raise ValueError("strong_scoreboard_confirmation_threshold must be in [0,1]")
        if not (0.0 <= self.moderate_scoreboard_confirmation_threshold <= 1.0):
            raise ValueError("moderate_scoreboard_confirmation_threshold must be in [0,1]")
        if not (0.0 <= self.weak_scoreboard_confirmation_threshold <= 1.0):
            raise ValueError("weak_scoreboard_confirmation_threshold must be in [0,1]")
        if self.strong_scoreboard_confirmation_threshold < self.moderate_scoreboard_confirmation_threshold:
            raise ValueError("strong_scoreboard_confirmation_threshold must be >= moderate threshold")
        if self.moderate_scoreboard_confirmation_threshold < self.weak_scoreboard_confirmation_threshold:
            raise ValueError("moderate_scoreboard_confirmation_threshold must be >= weak threshold")
        fi8_weights = [
            self.scoreboard_visibility_weight, self.scoreboard_stability_weight,
            self.scoreboard_change_proxy_weight, self.game_phase_context_weight,
            self.replay_state_alignment_weight, self.terminal_state_alignment_weight,
            self.aftermath_state_consistency_weight]
        for w in fi8_weights:
            if not (0.0 <= w <= 1.0): raise ValueError("scoreboard weights must be in [0,1]")
        if sum(fi8_weights) <= 0: raise ValueError("scoreboard positive weights must not all be zero")
        for pname in ("scoreboard_missing_penalty_max", "unstable_state_penalty_max",
                       "weak_terminal_alignment_penalty_max", "false_confirmation_penalty_max"):
            v = getattr(self, pname)
            if not (0.0 <= v <= 1.0): raise ValueError(f"{pname} must be in [0,1]")
        if not isinstance(self.scoreboard_confirmation_affects_candidate_confidence, bool):
            raise ValueError("scoreboard_confirmation_affects_candidate_confidence must be a boolean")
        if not (0.0 <= self.scoreboard_adjustment_max_boost <= 1.0):
            raise ValueError("scoreboard_adjustment_max_boost must be in [0,1]")
        if not (0.0 <= self.scoreboard_adjustment_max_penalty <= 1.0):
            raise ValueError("scoreboard_adjustment_max_penalty must be in [0,1]")

        # FI-9: Play-State Inference validation
        if not isinstance(self.play_state_inference_enabled, bool):
            raise ValueError("play_state_inference_enabled must be a boolean")
        if not (0.0 <= self.clear_open_play_attacking_sequence_threshold <= 1.0):
            raise ValueError("clear_open_play_attacking_sequence_threshold must be in [0,1]")
        if not (0.0 <= self.transition_from_restart_into_open_play_threshold <= 1.0):
            raise ValueError("transition_from_restart_into_open_play_threshold must be in [0,1]")
        if not (0.0 <= self.set_piece_or_restart_like_sequence_threshold <= 1.0):
            raise ValueError("set_piece_or_restart_like_sequence_threshold must be in [0,1]")
        if not (0.0 <= self.stalled_or_reset_phase_threshold <= 1.0):
            raise ValueError("stalled_or_reset_phase_threshold must be in [0,1]")
        fi9_weights = [
            self.play_state_open_play_continuity_weight, self.play_state_progressive_ball_reentry_weight,
            self.play_state_restart_shape_penalty_inverse_weight, self.play_state_attack_progression_alignment_weight,
            self.play_state_terminal_followthrough_compatibility_weight, self.play_state_tempo_escalation_weight,
            self.play_state_play_state_consensus_weight]
        for w in fi9_weights:
            if not (0.0 <= w <= 1.0): raise ValueError("play_state weights must be in [0,1]")
        if sum(fi9_weights) <= 0: raise ValueError("play_state positive weights must not all be zero")
        for pname in ("play_state_static_setup_penalty_max", "play_state_low_ball_activation_penalty_max",
                       "play_state_restart_like_shape_penalty_max", "play_state_weak_attack_resolution_penalty_max",
                       "play_state_abrupt_non_play_reset_penalty_max"):
            v = getattr(self, pname)
            if not (0.0 <= v <= 1.0): raise ValueError(f"{pname} must be in [0,1]")
        if not isinstance(self.play_state_affects_candidate_confidence, bool):
            raise ValueError("play_state_affects_candidate_confidence must be a boolean")
        if not (0.0 <= self.play_state_adjustment_max_boost <= 1.0):
            raise ValueError("play_state_adjustment_max_boost must be in [0,1]")
        if not (0.0 <= self.play_state_adjustment_max_penalty <= 1.0):
            raise ValueError("play_state_adjustment_max_penalty must be in [0,1]")

        if self.evidence_card_verbosity_mode not in {"compact", "verbose"}:
            raise ValueError("evidence_card_verbosity_mode must be one of: compact, verbose")
        if self.non_goal_audio_spike_threshold < 0:
            raise ValueError("non_goal_audio_spike_threshold must be >= 0")
        if self.non_goal_motion_spike_threshold < 0:
            raise ValueError("non_goal_motion_spike_threshold must be >= 0")
        if self.non_goal_shot_change_threshold < 0:
            raise ValueError("non_goal_shot_change_threshold must be >= 0")
        if self.non_goal_aftermath_no_score_change_window <= 0:
            raise ValueError("non_goal_aftermath_no_score_change_window must be > 0")
        if not (0.0 <= self.non_goal_candidate_min_score <= 1.0):
            raise ValueError("non_goal_candidate_min_score must be between 0 and 1")
        if self.max_non_goal_events_to_return < 1:
            raise ValueError("max_non_goal_events_to_return must be >= 1")
        if self.non_goal_duplicate_suppression_gap < 0:
            raise ValueError("non_goal_duplicate_suppression_gap must be >= 0")
        non_goal_weight_sum = (
            self.non_goal_audio_weight
            + self.non_goal_motion_weight
            + self.non_goal_shot_change_weight
            + self.non_goal_replay_like_support_weight
            + self.non_goal_scoreboard_non_change_weight
        )
        if non_goal_weight_sum <= 0:
            raise ValueError("non_goal detection weights must not all be zero")
        if self.max_non_goal_outputs < 1:
            raise ValueError("max_non_goal_outputs must be >= 1")
        if not (0.0 <= self.non_goal_min_render_threshold <= 1.0):
            raise ValueError("non_goal_min_render_threshold must be between 0 and 1")
        if not (0.0 <= self.save_candidate_min_render_threshold <= 1.0):
            raise ValueError("save_candidate_min_render_threshold must be between 0 and 1")
        if not (0.0 <= self.near_miss_candidate_min_render_threshold <= 1.0):
            raise ValueError("near_miss_candidate_min_render_threshold must be between 0 and 1")
        non_goal_ranking_weight_sum = (
            self.non_goal_ranking_audio_weight
            + self.non_goal_ranking_motion_weight
            + self.non_goal_ranking_shot_change_weight
            + self.non_goal_ranking_replay_like_support_weight
            + self.non_goal_ranking_confidence_weight
        )
        if non_goal_ranking_weight_sum <= 0:
            raise ValueError("non_goal ranking weights must not all be zero")
        save_split_weight_sum = (
            self.save_candidate_replay_support_weight
            + self.save_candidate_reaction_shape_weight
            + self.save_candidate_audio_persistence_weight
            + self.save_candidate_late_window_weight
            + self.save_candidate_shot_change_weight
        )
        if save_split_weight_sum <= 0:
            raise ValueError("save-candidate split weights must not all be zero")
        near_miss_split_weight_sum = (
            self.near_miss_candidate_shot_change_weight
            + self.near_miss_candidate_audio_peak_weight
            + self.near_miss_candidate_motion_weight
            + self.near_miss_candidate_early_window_weight
            + self.near_miss_candidate_low_replay_penalty_weight
        )
        if near_miss_split_weight_sum <= 0:
            raise ValueError("near-miss split weights must not all be zero")
        blocked_shot_split_weight_sum = (
            self.blocked_shot_candidate_shot_change_weight
            + self.blocked_shot_candidate_interruption_profile_weight
            + self.blocked_shot_candidate_reaction_shape_weight
            + self.blocked_shot_candidate_audio_persistence_weight
            + self.blocked_shot_candidate_mid_replay_weight
        )
        if blocked_shot_split_weight_sum <= 0:
            raise ValueError("blocked-shot split weights must not all be zero")
        if self.non_goal_label_ambiguity_threshold < 0:
            raise ValueError("non_goal_label_ambiguity_threshold must be >= 0")
        if self.non_goal_label_min_margin < 0:
            raise ValueError("non_goal_label_min_margin must be >= 0")
        if self.non_goal_ambiguous_label_behavior not in {"keep_higher_score", "prefer_near_miss", "prefer_save", "prefer_blocked_shot"}:
            raise ValueError("non_goal_ambiguous_label_behavior must be a supported value")
        if not (0.0 <= self.blocked_shot_candidate_min_render_threshold <= 1.0):
            raise ValueError("blocked_shot_candidate_min_render_threshold must be between 0 and 1")
        if self.non_goal_ambiguity_render_penalty < 0:
            raise ValueError("non_goal_ambiguity_render_penalty must be >= 0")
        if not (0.0 <= self.non_goal_ambiguity_review_threshold <= 1.0):
            raise ValueError("non_goal_ambiguity_review_threshold must be between 0 and 1")
        if self.non_goal_micro_window_step_seconds <= 0:
            raise ValueError("non_goal_micro_window_step_seconds must be > 0")
        if self.non_goal_micro_localization_preferred_max_clip_length <= 0:
            raise ValueError("non_goal_micro_localization_preferred_max_clip_length must be > 0")
        if self.non_goal_micro_localization_proximity_scale_seconds <= 0:
            raise ValueError("non_goal_micro_localization_proximity_scale_seconds must be > 0")
        if self.non_goal_micro_window_sizes is not None:
            if not self.non_goal_micro_window_sizes:
                raise ValueError("non_goal_micro_window_sizes must not be empty when provided")
            if any(size <= 0 for size in self.non_goal_micro_window_sizes):
                raise ValueError("non_goal_micro_window_sizes must all be > 0")
        non_goal_micro_weight_sum = (
            self.non_goal_micro_localization_shot_change_weight
            + self.non_goal_micro_localization_audio_weight
            + self.non_goal_micro_localization_motion_weight
            + self.non_goal_micro_localization_replay_weight
            + self.non_goal_micro_localization_proximity_weight
        )
        if non_goal_micro_weight_sum <= 0:
            raise ValueError("non_goal micro-localization weights must not all be zero")
        if self.build_up_search_back_window_seconds <= 0:
            raise ValueError("build_up_search_back_window_seconds must be > 0")
        if self.build_up_candidate_step_seconds <= 0:
            raise ValueError("build_up_candidate_step_seconds must be > 0")
        if self.build_up_candidate_window_sizes is not None:
            if not self.build_up_candidate_window_sizes:
                raise ValueError("build_up_candidate_window_sizes must not be empty when provided")
            if any(size <= 0 for size in self.build_up_candidate_window_sizes):
                raise ValueError("build_up_candidate_window_sizes must all be > 0")
        if self.max_build_up_outputs < 1:
            raise ValueError("max_build_up_outputs must be >= 1")
        build_up_weight_sum = (
            self.build_up_motion_weight
            + self.build_up_shot_change_weight
            + self.build_up_proximity_weight
            + self.build_up_event_structure_weight
            + self.build_up_audio_weight
        )
        if build_up_weight_sum <= 0:
            raise ValueError("build-up weights must not all be zero")
        if self.dribble_candidate_step_seconds <= 0:
            raise ValueError("dribble_candidate_step_seconds must be > 0")
        if self.dribble_candidate_window_sizes is not None:
            if not self.dribble_candidate_window_sizes:
                raise ValueError("dribble_candidate_window_sizes must not be empty when provided")
            if any(size <= 0 for size in self.dribble_candidate_window_sizes):
                raise ValueError("dribble_candidate_window_sizes must all be > 0")
        if self.dribble_sustained_motion_threshold <= 0:
            raise ValueError("dribble_sustained_motion_threshold must be > 0")
        if self.dribble_sustained_motion_threshold_score < 0:
            raise ValueError("dribble_sustained_motion_threshold_score must be >= 0")
        if self.max_dribble_outputs < 1:
            raise ValueError("max_dribble_outputs must be >= 1")
        if self.dribble_candidate_score_threshold < 0:
            raise ValueError("dribble_candidate_score_threshold must be >= 0")
        dribble_weight_sum = (
            self.dribble_sustained_motion_weight
            + self.dribble_directional_continuity_weight
            + self.dribble_low_cut_density_weight
            + self.dribble_attack_phase_weight
            + self.dribble_audio_support_weight
        )
        if dribble_weight_sum <= 0:
            raise ValueError("dribble weights must not all be zero")
        if self.dribble_sequence_lead_in_seconds < 0:
            raise ValueError("dribble_sequence_lead_in_seconds must be >= 0")
        if self.dribble_sequence_aftermath_seconds < 0:
            raise ValueError("dribble_sequence_aftermath_seconds must be >= 0")
        if self.dribble_sequence_max_duration <= 0:
            raise ValueError("dribble_sequence_max_duration must be > 0")
        if self.dribble_sequence_min_coherence_score < 0:
            raise ValueError("dribble_sequence_min_coherence_score must be >= 0")
        if self.max_dribble_sequence_outputs < 1:
            raise ValueError("max_dribble_sequence_outputs must be >= 1")
        if self.minimum_dribble_sequence_score < 0:
            raise ValueError("minimum_dribble_sequence_score must be >= 0")
        if self.dribble_sequence_ranking_weights is not None:
            required_keys = {
                "peak_strength",
                "coherence_score",
                "duration_fitness",
                "context_fill",
                "motion_continuity",
                "low_cut_density_consistency",
                "caption_readiness",
            }
            missing_keys = required_keys.difference(self.dribble_sequence_ranking_weights.keys())
            if missing_keys:
                raise ValueError(f"dribble_sequence_ranking_weights missing keys: {sorted(missing_keys)}")
        if self.max_sequence_outputs_per_event < 1:
            raise ValueError("max_sequence_outputs_per_event must be >= 1")
        if self.sequence_packaging_mode not in {"structured"}:
            raise ValueError("sequence_packaging_mode must be a supported value")
        if self.max_merged_sequence_duration <= 0:
            raise ValueError("max_merged_sequence_duration must be > 0")
        if self.sequence_merge_mode not in {"strict", "flexible"}:
            raise ValueError("sequence_merge_mode must be a supported value")
        if self.target_merged_sequence_duration <= 0:
            raise ValueError("target_merged_sequence_duration must be > 0")
        if self.max_setup_contribution < 0:
            raise ValueError("max_setup_contribution must be >= 0")
        if self.min_payoff_contribution <= 0:
            raise ValueError("min_payoff_contribution must be > 0")
        if self.max_reaction_contribution < 0:
            raise ValueError("max_reaction_contribution must be >= 0")
        if self.replay_like_inclusion_threshold < 0:
            raise ValueError("replay_like_inclusion_threshold must be >= 0")
        if self.pacing_mode not in {"balanced", "payoff_heavy", "reaction_heavy"}:
            raise ValueError("pacing_mode must be a supported value")
        if self.max_final_sequence_outputs < 1:
            raise ValueError("max_final_sequence_outputs must be >= 1")
        if self.minimum_final_sequence_score < 0:
            raise ValueError("minimum_final_sequence_score must be >= 0")
        if self.final_sequence_ranking_weights is not None:
            required_keys = {
                "payoff_strength",
                "sequence_coherence",
                "duration_fitness",
                "replay_value",
                "trust_signal",
                "ambiguity_penalty",
            }
            missing_keys = required_keys.difference(self.final_sequence_ranking_weights.keys())
            if missing_keys:
                raise ValueError(f"final_sequence_ranking_weights missing keys: {sorted(missing_keys)}")
        if self.max_final_exports < 1:
            raise ValueError("max_final_exports must be >= 1")
        if self.max_exports_per_candidate_source is not None and self.max_exports_per_candidate_source < 1:
            raise ValueError("max_exports_per_candidate_source must be >= 1 when provided")
        if self.max_review_promoted_exports is not None and self.max_review_promoted_exports < 0:
            raise ValueError("max_review_promoted_exports must be >= 0 when provided")
        if self.minimum_trusted_baseline_exports < 0:
            raise ValueError("minimum_trusted_baseline_exports must be >= 0")
        if self.diversity_penalty_mode not in {"soft_cap", "strict"}:
            raise ValueError("diversity_penalty_mode must be a supported value")
        if self.diversity_selection_mode not in {"greedy_with_backfill", "strict_caps"}:
            raise ValueError("diversity_selection_mode must be a supported value")
        if self.bulk_export_naming_mode not in {"ranked_bundle", "timestamped_bundle"}:
            raise ValueError("bulk_export_naming_mode must be a supported value")
        if self.export_name_mode not in {"descriptive_ranked", "compact_ranked"}:
            raise ValueError("export_name_mode must be a supported value")
        if self.allowed_priority_tags is not None:
            supported_tags = {
                "top_pick",
                "strongest_payoff",
                "safest_trusted",
                "review_upside",
                "sequence_story_pick",
            }
            unsupported = set(self.allowed_priority_tags).difference(supported_tags)
            if unsupported:
                raise ValueError(f"allowed_priority_tags contains unsupported values: {sorted(unsupported)}")
        if self.export_index_format not in {"json", "json_and_md"}:
            raise ValueError("export_index_format must be a supported value")
        if self.export_review_page_format not in {"html"}:
            raise ValueError("export_review_page_format must be a supported value")
        if self.export_mix_summary_format not in {"json", "json_and_md"}:
            raise ValueError("export_mix_summary_format must be a supported value")
        if self.actor_tracking_window_padding < 0:
            raise ValueError("actor_tracking_window_padding must be >= 0")
        if self.min_actor_track_length < 1:
            raise ValueError("min_actor_track_length must be >= 1")
        if self.max_actor_tracks_per_window < 1:
            raise ValueError("max_actor_tracks_per_window must be >= 1")
        if self.actor_track_motion_weight < 0 or self.actor_track_continuity_weight < 0:
            raise ValueError("actor track weights must be >= 0")
        if self.actor_linking_max_time_gap < 0:
            raise ValueError("actor_linking_max_time_gap must be >= 0")
        if not (0.0 <= self.actor_linking_min_confidence <= 1.0):
            raise ValueError("actor_linking_min_confidence must be between 0 and 1")
        if (
            self.actor_link_motion_similarity_weight < 0
            or self.actor_link_position_continuity_weight < 0
            or self.actor_link_track_score_weight < 0
        ):
            raise ValueError("actor link weights must be >= 0")
        if not (0.0 <= self.jersey_cue_min_confidence <= 1.0):
            raise ValueError("jersey_cue_min_confidence must be between 0 and 1")
        if self.jersey_cue_crop_scale <= 0:
            raise ValueError("jersey_cue_crop_scale must be > 0")
        if self.max_jersey_cue_attempts_per_actor < 1:
            raise ValueError("max_jersey_cue_attempts_per_actor must be >= 1")
        if self.jersey_cue_merge_mode not in {"highest_confidence", "consensus_then_highest"}:
            raise ValueError("jersey_cue_merge_mode must be a supported value")
        if self.actor_side_inference_mode not in {"horizontal_progression"}:
            raise ValueError("actor_side_inference_mode must be a supported value")
        if not (0.0 <= self.min_roster_context_confidence <= 1.0):
            raise ValueError("min_roster_context_confidence must be between 0 and 1")
        if self.max_roster_candidates_per_actor < 1:
            raise ValueError("max_roster_candidates_per_actor must be >= 1")
        if not (0.0 <= self.candidate_retrieval_min_confidence <= 1.0):
            raise ValueError("candidate_retrieval_min_confidence must be between 0 and 1")
        if self.max_retrieved_clips_per_candidate < 1:
            raise ValueError("max_retrieved_clips_per_candidate must be >= 1")
        if not (0.0 <= self.candidate_query_min_confidence <= 1.0):
            raise ValueError("candidate_query_min_confidence must be between 0 and 1")
        if self.max_query_results_per_candidate < 1:
            raise ValueError("max_query_results_per_candidate must be >= 1")
        if self.candidate_query_default_sort_mode not in {"asset_then_event_type_then_index"}:
            raise ValueError("candidate_query_default_sort_mode must be a supported value")
        if self.candidate_discovery_sort_mode not in {"clip_count_desc_then_key", "key_asc"}:
            raise ValueError("candidate_discovery_sort_mode must be a supported value")
        if self.max_discovered_candidates < 0:
            raise ValueError("max_discovered_candidates must be >= 0")
        if self.candidate_label_style not in {"verbose", "compact"}:
            raise ValueError("candidate_label_style must be a supported value")
        if self.candidate_label_fallback_mode not in {"candidate_ref", "raw_key"}:
            raise ValueError("candidate_label_fallback_mode must be a supported value")
        if self.max_examples_per_event_type < 1:
            raise ValueError("max_examples_per_event_type must be >= 1")
        if self.candidate_profile_sort_mode not in {"clip_count_desc_then_key", "key_asc", "confidence_desc_then_key"}:
            raise ValueError("candidate_profile_sort_mode must be a supported value")
        if not (0.0 <= self.candidate_consolidation_min_confidence <= 1.0):
            raise ValueError("candidate_consolidation_min_confidence must be between 0 and 1")
        if self.max_profiles_per_consolidated_candidate < 0:
            raise ValueError("max_profiles_per_consolidated_candidate must be >= 0")
        if not (0.0 <= self.cross_asset_candidate_query_min_confidence <= 1.0):
            raise ValueError("cross_asset_candidate_query_min_confidence must be between 0 and 1")
        if self.max_cross_asset_query_results < 0:
            raise ValueError("max_cross_asset_query_results must be >= 0")
        if self.max_cross_asset_examples_per_event_type < 1:
            raise ValueError("max_cross_asset_examples_per_event_type must be >= 1")
        if self.cross_asset_candidate_profile_sort_mode not in {"merge_confidence_desc_then_key", "clip_count_desc_then_key", "key_asc"}:
            raise ValueError("cross_asset_candidate_profile_sort_mode must be a supported value")
        if not (0.0 <= self.minimum_cross_asset_candidate_score <= 1.0):
            raise ValueError("minimum_cross_asset_candidate_score must be between 0 and 1")
        if self.max_ranked_cross_asset_candidates < 0:
            raise ValueError("max_ranked_cross_asset_candidates must be >= 0")
        if self.max_top_overall_clips_per_candidate < 0:
            raise ValueError("max_top_overall_clips_per_candidate must be >= 0")
        if self.max_top_dribble_clips_per_candidate < 0:
            raise ValueError("max_top_dribble_clips_per_candidate must be >= 0")
        if self.max_top_build_up_clips_per_candidate < 0:
            raise ValueError("max_top_build_up_clips_per_candidate must be >= 0")
        if self.candidate_clip_selection_sort_mode not in {"confidence_desc_then_index", "side_confidence_desc_then_index", "asset_then_event_type_then_index"}:
            raise ValueError("candidate_clip_selection_sort_mode must be a supported value")
        if not (0.0 <= self.candidate_clip_selection_min_confidence <= 1.0):
            raise ValueError("candidate_clip_selection_min_confidence must be between 0 and 1")
        if self.max_exported_clips_per_candidate < 0:
            raise ValueError("max_exported_clips_per_candidate must be >= 0")
        if self.candidate_export_naming_mode not in {"key_label", "key_only", "label_only", "label_key"}:
            raise ValueError("candidate_export_naming_mode must be a supported value")
        if self.candidate_reel_order_mode not in {"overall_then_category", "category_then_confidence", "confidence_then_category"}:
            raise ValueError("candidate_reel_order_mode must be a supported value")
        if self.max_candidate_reel_duration < 0:
            raise ValueError("max_candidate_reel_duration must be >= 0")
        if self.candidate_reel_merge_mode not in {"concat"}:
            raise ValueError("candidate_reel_merge_mode must be a supported value")
        if self.candidate_reel_title_mode not in {"label_and_key", "label_only", "key_only", "rank_label"}:
            raise ValueError("candidate_reel_title_mode must be a supported value")
        if not self.candidate_reel_presentation_output_suffix:
            raise ValueError("candidate_reel_presentation_output_suffix must not be empty")
        if not (0.0 <= self.minimum_candidate_reel_score <= 1.0):
            raise ValueError("minimum_candidate_reel_score must be between 0 and 1")
        if self.max_ranked_candidate_reels < 0:
            raise ValueError("max_ranked_candidate_reels must be >= 0")
        if self.max_final_candidate_reel_exports < 0:
            raise ValueError("max_final_candidate_reel_exports must be >= 0")
        if not self.final_candidate_reel_export_dir_name:
            raise ValueError("final_candidate_reel_export_dir_name must not be empty")
        if not (0.0 <= self.dribble_quality_min_score <= 1.0):
            raise ValueError("dribble_quality_min_score must be between 0 and 1")
        if not (0.0 <= self.buildup_quality_min_score <= 1.0):
            raise ValueError("buildup_quality_min_score must be between 0 and 1")
        if self.quality_refinement_penalty_mode not in {"additive", "multiplicative"}:
            raise ValueError("quality_refinement_penalty_mode must be a supported value")
        if not (0.0 <= self.minimum_refined_candidate_confidence <= 1.0):
            raise ValueError("minimum_refined_candidate_confidence must be between 0 and 1")
        if self.candidate_confidence_penalty_mode not in {"additive", "multiplicative"}:
            raise ValueError("candidate_confidence_penalty_mode must be a supported value")
        if self.non_goal_caption_preset is not None and self.non_goal_caption_preset not in {"white_green_white", "brown_white_brown", "all_white"}:
            raise ValueError("non_goal_caption_preset must be a supported preset when provided")
        if self.non_goal_caption_tone_style_mode not in {"balanced", "hype", "broadcast"}:
            raise ValueError("non_goal_caption_tone_style_mode must be a supported value")
        if self.non_goal_copy_aggressiveness not in {"low", "medium", "high"}:
            raise ValueError("non_goal_copy_aggressiveness must be a supported value")
        if self.review_decision_overrides is not None:
            for item in self.review_decision_overrides:
                if not isinstance(item, dict):
                    raise ValueError("review_decision_overrides entries must be dicts")
                decision = item.get("review_decision")
                if decision not in {"approved_for_render", "remain_review_only", "rejected_after_review"}:
                    raise ValueError("review_decision_overrides review_decision must be supported")
        if self.clip_length_bias not in {"shorter", "balanced", "longer"}:
            raise ValueError("clip_length_bias must be one of: shorter, balanced, longer")

        if not (0.0 <= self.review_confidence <= 1.0):
            raise ValueError("review_confidence must be between 0.0 and 1.0")
        if not (0.0 <= self.auto_accept_confidence <= 1.0):
            raise ValueError("auto_accept_confidence must be between 0.0 and 1.0")
        if self.review_confidence > self.auto_accept_confidence:
            raise ValueError("review_confidence must be <= auto_accept_confidence")

        if self.expected_match_tolerance_seconds < 0:
            raise ValueError("expected_match_tolerance_seconds must be >= 0")
        if self.max_distribution_title_variants <= 0:
            raise ValueError("max_distribution_title_variants must be >= 1")
        if self.max_distribution_description_variants <= 0:
            raise ValueError("max_distribution_description_variants must be >= 1")
        if self.max_distribution_tag_variants <= 0:
            raise ValueError("max_distribution_tag_variants must be >= 1")
        if self.max_distribution_queued_entries < 0:
            raise ValueError("max_distribution_queued_entries must be >= 0")
        if self.repetition_lookback_window <= 0:
            raise ValueError("repetition_lookback_window must be >= 1")
        if not (0.0 <= self.freshness_weighting <= 1.0):
            raise ValueError("freshness_weighting must be between 0 and 1")
        if not (0.0 <= self.rotation_hold_threshold <= 1.0):
            raise ValueError("rotation_hold_threshold must be between 0 and 1")
        if not (0.0 <= self.quality_hold_threshold <= 1.0):
            raise ValueError("quality_hold_threshold must be between 0 and 1")
        if self.already_distributed_penalty_cap <= 0:
            raise ValueError("already_distributed_penalty_cap must be > 0")
        if self.pipeline_execution_mode not in {"strict_real_only", "allow_fallback", "debug_synthetic"}:
            raise ValueError("pipeline_execution_mode must be one of: strict_real_only, allow_fallback, debug_synthetic")
        if self.pipeline_execution_mode == "strict_real_only" and not self.strict_real_blocks_synthetic_generation:
            raise ValueError("strict_real_only mode requires strict_real_blocks_synthetic_generation=True")
        if self.pipeline_execution_mode == "strict_real_only" and not self.strict_real_blocks_reconstructed_outputs:
            raise ValueError("strict_real_only mode requires strict_real_blocks_reconstructed_outputs=True")
        if self.pipeline_execution_mode == "debug_synthetic" and not self.truth_source_tracking_enabled:
            raise ValueError("debug_synthetic mode requires truth_source_tracking_enabled=True")
        if not isinstance(self.surface_truth_state_in_ui, bool) or not isinstance(self.surface_truth_state_in_api, bool):
            raise ValueError("surface_truth_state_in_ui and surface_truth_state_in_api must be booleans")
        if not isinstance(self.allow_fallback_render_modes, bool) or not isinstance(self.allow_fallback_metadata_modes, bool):
            raise ValueError("allow_fallback_render_modes and allow_fallback_metadata_modes must be booleans")
        if self.max_upload_size_bytes <= 0:
            raise ValueError("max_upload_size_bytes must be > 0")
        if self.pipeline_stage_timeout_sec <= 0:
            raise ValueError("pipeline_stage_timeout_sec must be > 0")
        if not isinstance(self.upload_pipeline_enabled, bool):
            raise ValueError("upload_pipeline_enabled must be a boolean")
        if not isinstance(self.normalized_upload_errors_enabled, bool):
            raise ValueError("normalized_upload_errors_enabled must be a boolean")
        if not isinstance(self.stage_contracts_enabled, bool):
            raise ValueError("stage_contracts_enabled must be a boolean")
        if not isinstance(self.orchestrator_decomposition_enabled, bool):
            raise ValueError("orchestrator_decomposition_enabled must be a boolean")
        if not isinstance(self.auto_kickoff_after_upload_enabled, bool):
            raise ValueError("auto_kickoff_after_upload_enabled must be a boolean")
        if self.pipeline_execution_mode == "strict_real_only" and not self.stage_contracts_enabled:
            raise ValueError("strict_real_only mode requires stage_contracts_enabled=True")
        if not isinstance(self.durable_job_runner_enabled, bool):
            raise ValueError("durable_job_runner_enabled must be a boolean")
        if not self.job_store_path:
            raise ValueError("job_store_path must be configured")
        if self.job_retry_limit <= 0:
            raise ValueError("job_retry_limit must be > 0")
        if self.job_poll_interval_sec <= 0:
            raise ValueError("job_poll_interval_sec must be > 0")
        if not isinstance(self.mark_running_jobs_interrupted_on_startup, bool):
            raise ValueError("mark_running_jobs_interrupted_on_startup must be a boolean")
        if not isinstance(self.persist_stage_checkpoints, bool):
            raise ValueError("persist_stage_checkpoints must be a boolean")
        if not isinstance(self.persist_job_trace, bool):
            raise ValueError("persist_job_trace must be a boolean")
        if not isinstance(self.allow_whole_job_retry, bool):
            raise ValueError("allow_whole_job_retry must be a boolean")
        if not isinstance(self.allow_stage_resume, bool):
            raise ValueError("allow_stage_resume must be a boolean")
        if self.allow_stage_resume and not self.persist_stage_checkpoints:
            raise ValueError("allow_stage_resume requires persist_stage_checkpoints=True")
        if self.distribution_platform_target_defaults is not None:
            supported_targets = {"youtube_shorts", "tiktok_vertical", "instagram_reels"}
            invalid = set(self.distribution_platform_target_defaults).difference(supported_targets)
            if invalid:
                raise ValueError(
                    f"distribution_platform_target_defaults contains unsupported values: {sorted(invalid)}"
                )
        if not isinstance(self.long_form_enabled, bool):
            raise ValueError("long_form_enabled must be a boolean")
        if self.long_form_target_duration_min_sec < 180.0:
            raise ValueError("long_form_target_duration_min_sec must be >= 180")
        if self.long_form_target_duration_max_sec <= self.long_form_target_duration_min_sec:
            raise ValueError("long_form_target_duration_max_sec must be > long_form_target_duration_min_sec")
        if self.long_form_variant_count < 1:
            raise ValueError("long_form_variant_count must be >= 1")
        if self.long_form_min_clips < 1:
            raise ValueError("long_form_min_clips must be >= 1")
        if self.long_form_max_clips < self.long_form_min_clips:
            raise ValueError("long_form_max_clips must be >= long_form_min_clips")
        if not isinstance(self.long_form_enable_audio_normalization, bool):
            raise ValueError("long_form_enable_audio_normalization must be a boolean")
        if not isinstance(self.long_form_enable_transitions, bool):
            raise ValueError("long_form_enable_transitions must be a boolean")
        if self.long_form_buffer_sec < 0 or self.long_form_buffer_sec > self.long_form_max_buffer_sec:
            raise ValueError("long_form_buffer_sec must be between 0 and long_form_max_buffer_sec")
        if self.long_form_max_buffer_sec < 10:
            raise ValueError("long_form_max_buffer_sec must be >= 10")

        # RG-Q4 Validation
        if not (0.0 <= self.query_success_bias_threshold <= 1.0):
            raise ValueError("query_success_bias_threshold must be between 0 and 1")
        if not (0.0 <= self.query_generation_min_confidence <= 1.0):
            raise ValueError("query_generation_min_confidence must be between 0 and 1")
        if self.query_max_suggestions <= 0:
            raise ValueError("query_max_suggestions must be > 0")

        # Upload limit validation
        if self.soft_upload_limit_bytes <= 0:
            raise ValueError("soft_upload_limit_bytes must be positive")
        if self.max_upload_size_bytes <= self.soft_upload_limit_bytes:
            raise ValueError("max_upload_size_bytes must be greater than soft_upload_limit_bytes")
