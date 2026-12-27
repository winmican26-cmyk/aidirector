// RG-6: Core type definitions for the SaaS frontend
// Maps UI binding contract (Batch 110) + API facade spec (Batch 112) to frontend types

// ─── Status & Status Chips ─────────────────────────────────────
export type JobStatus =
  | 'processing'
  | 'running'
  | 'complete'
  | 'failed'
  | 'queued'
  | 'uploading'
  | 'recoverable_interrupted';

export type ClipStatus =
  | 'ready_for_export'
  | 'ready_for_export_with_warnings'
  | 'blocked_from_export'
  | 'suppressed_from_export';

export type RenderExecutionStatus =
  | 'render_succeeded'
  | 'render_succeeded_with_warnings'
  | 'render_failed'
  | 'render_skipped_blocked'
  | 'render_skipped_suppressed';

export type CaptionModeLabel =
  | 'single_hook_caption'
  | 'two_stage_caption'
  | 'minimal_reaction_caption'
  | 'commentary_light_caption'
  | 'text_suppressed_for_visual_clarity';

export type CaptionStyleLabel =
  | 'viral_short_hook'
  | 'football_commentary_light'
  | 'reaction_punch'
  | 'calm_descriptive'
  | 'minimal_clean';

export type EventTypeLabel =
  | 'likely_shot_like_action'
  | 'likely_cross_like_delivery'
  | 'likely_cutback_or_final_pass'
  | 'likely_dribble_breakthrough'
  | 'likely_scramble_box_action'
  | 'likely_save_like_aftermath'
  | 'likely_clearance_or_reset_touch'
  | 'unresolved_or_ambiguous_action';

export type DistributionStatus =
  | 'ready_for_distribution'
  | 'ready_for_distribution_with_warnings'
  | 'held_for_rotation'
  | 'held_for_quality'
  | 'already_distributed'
  | 'blocked_from_distribution';

export type PlatformTarget =
  | 'youtube_shorts'
  | 'tiktok_vertical'
  | 'instagram_reels';

export type TruthSource = 'real' | 'fallback' | 'synthetic' | 'reconstructed' | 'unknown';
export type TruthConfidenceClass = 'high_truth' | 'medium_truth' | 'low_truth' | 'non_truth_demo_only';
export type ProductSafeTruthState =
  | 'fully_real'
  | 'degraded_but_honest'
  | 'synthetic_demo_only'
  | 'reconstructed_partial_state'
  | 'not_safe_for_claims';

export type PreviewIntegrityStatus = 'preview_verified' | 'preview_mismatch' | 'preview_missing';
export type CaptionStatus = 'captions_rendered' | 'captions_suppressed' | 'captions_missing' | 'captions_failed';
export type AudioStatus = 'audio_present' | 'audio_missing' | 'audio_muted_fallback';
export type PreviewRenderState = 'render_clean' | 'render_degraded' | 'render_failed';

export interface PreviewInfo {
  preview_url?: string;
  export_url?: string;
  preview_integrity_status: PreviewIntegrityStatus;
  preview_matches_export_output: boolean;
  preview_file_exists: boolean;
  preview_duration_sec?: number;
  export_duration_sec?: number;
}

export interface PreviewVerificationState {
  caption_status: CaptionStatus;
  audio_status: AudioStatus;
  render_state: PreviewRenderState;
  truth_source: TruthSource;
  degraded_render_success: boolean;
  fallback_mode_used?: string;
}

export interface PlatformTargetRecommendation {
  platform_target: PlatformTarget;
  recommended: boolean;
  selected?: boolean;
  weak_fit?: boolean;
  fit_note?: string;
  fit_score?: number;
}

// ─── Pipeline Stage ────────────────────────────────────────────
export type PipelineStage =
  | 'upload'
  | 'analysis'
  | 'football_intelligence'
  | 'render'
  | 'export_ready';

// ─── Core Models ──────────────────────────────────────────────
export interface Job {
  job_id: string;
  title: string;
  source_video_name: string;
  source_video?: string;
  source_video_path?: string;
  status: JobStatus;
  durable_status?: string;
  created_at: string;
  updated_at: string;
  started_at?: string;
  finished_at?: string | null;
  total_clips: number;
  ready_clips: number;
  blocked_clips: number;
  suppressed_clips: number;
  warning_clips: number;
  pipeline_stage: string;
  progress_percent: number;
  execution_mode?: string;
  truth_stage_summary?: Record<string, TruthSource>;
  truth_counts?: Record<string, number>;
  product_safe_truth_state?: ProductSafeTruthState;
  user_visible_synthetic_present?: boolean;
  retryable?: boolean;
  retry_count?: number;
  last_error_code?: string | null;
  last_error_message?: string | null;
  warnings?: string[];
  blockers?: string[];
  plan?: string;
}


export interface ClipData {
  candidate_key: string;
  render_plan_id: string;
  execution_id: string;
  event_id?: string;
  event_type: EventTypeLabel;
  event_label?: string;
  short_description?: string;
  timestamp_label?: string;
  caption_mode: CaptionModeLabel;
  caption_style: CaptionStyleLabel;
  caption_text?: string;
  render_status: RenderExecutionStatus;
  export_status: ClipStatus;
  output_file_path?: string;
  download_url?: string;
  output_file_exists: boolean;
  output_duration_sec: number;
  output_width: number;
  output_height: number;
  render_qc_score: number;
  render_qc_score_v2?: number;
  export_priority_score: number;
  crop_strategy: string;
  composition_strategy: string;
  dynamic_crop_applied: boolean;
  audio_present: boolean;
  text_render_style?: string;
  render_blockers?: string[];
  render_warnings?: string[];
  visual_quality_flags?: string[];
  rationale?: string;
  render_execution_rationale?: string;
  // Inspector detail
  packaging_quality_score?: number;
  framing_quality_score?: number;
  render_readiness_score?: number;
  caption_truth_safety_score?: number;
  text_overlay_plan?: TextOverlay[];
  crop_keyframes?: CropKeyframe[];
  // Error normalization fields
  preflight_status?: string;
  failure_stage?: string;
  normalized_error_code?: string;
  user_facing_error_message?: string;
  technical_error_details?: string;
  fallback_attempted?: boolean;
  fallback_mode_used?: string;
  degraded_render_success?: boolean;
  caption_expected_count?: number;
  caption_rendered_count?: number;
  caption_render_status?: string;
  caption_render_failure_stage?: string;
  caption_render_warning?: string;
  caption_suppression_reason?: string;
  truth_source?: TruthSource;
  truth_confidence_class?: TruthConfidenceClass;
  truth_fallback_reason?: string | null;
  strict_real_mode_blocked?: boolean;
  preview_url?: string;
  poster_url?: string;
  export_url?: string;
  preview_integrity_status?: PreviewIntegrityStatus;
  preview_matches_export_output?: boolean;
  preview_file_exists?: boolean;
  preview_duration_sec?: number;
  export_duration_sec?: number;
  source_start_sec?: number;
  source_end_sec?: number;
  context_before_sec?: number;
  context_after_sec?: number;
  caption_status?: CaptionStatus;
  audio_status?: AudioStatus;
  render_state?: PreviewRenderState;
  variant?: string;
  is_long_form?: boolean;
}

export interface TextOverlay {
  text_id: string;
  text_role: 'primary' | 'secondary' | 'commentary';
  text_content: string;
  start_sec: number;
  end_sec: number;
  region_label: string;
  text_box: { x: number; y: number; w: number; h: number };
  style_label: CaptionStyleLabel;
  safe_layout_confidence: number;
}

export interface CropKeyframe {
  time_sec: number;
  center_x: number;
  center_y: number;
  width: number;
  height: number;
  confidence: number;
  source_type: string;
}

export interface RenderOutputEntry {
  candidate_key: string;
  render_plan_id: string;
  execution_id: string;
  output_file_path: string;
  output_file_exists: boolean;
  render_execution_status: RenderExecutionStatus;
  render_validation_status: string;
  render_qc_score: number;
  render_qc_score_v2?: number;
  output_duration_sec: number;
  output_width: number;
  output_height: number;
  render_warnings?: string[];
  render_blockers?: string[];
  visual_quality_flags?: string[];
  audio_present?: boolean;
  dynamic_crop_applied?: boolean;
  text_render_style?: string;
  crop_strategy?: string;
  composition_strategy?: string;
  download_url?: string;
  caption_expected_count?: number;
  caption_rendered_count?: number;
  caption_render_status?: string;
  caption_render_failure_stage?: string;
  caption_render_warning?: string;
  caption_suppression_reason?: string;
  truth_source?: TruthSource;
  truth_confidence_class?: TruthConfidenceClass;
  truth_fallback_reason?: string | null;
  strict_real_mode_blocked?: boolean;
  preview_url?: string;
  export_url?: string;
  preview_integrity_status?: PreviewIntegrityStatus;
  preview_matches_export_output?: boolean;
  preview_file_exists?: boolean;
  preview_duration_sec?: number;
  export_duration_sec?: number;
  caption_status?: CaptionStatus;
  audio_status?: AudioStatus;
  render_state?: PreviewRenderState;
  variant?: string;
  is_long_form?: boolean;
}

export interface ExportManifest {
  job_id: string;
  render_registry_version: string;
  total_render_attempts: number;
  render_succeeded_count: number;
  render_succeeded_with_warnings_count: number;
  render_failed_count: number;
  render_skipped_blocked_count: number;
  render_skipped_suppressed_count: number;
  top_valid_outputs: RenderOutputEntry[];
  failed_outputs: RenderOutputEntry[];
  long_form_outputs?: RenderOutputEntry[];
  summary_stats: Record<string, unknown>;
  bulk_download_url?: string;
  selected_download_url?: string;
  truth_source?: TruthSource;
  truth_confidence_class?: TruthConfidenceClass;
  truth_fallback_reason?: string | null;
  strict_real_mode_blocked?: boolean;
}

export interface DistributionEntry {
  distribution_entry_id: string;
  candidate_key: string;
  delivery_bundle_id: string;
  distribution_priority_score: number;
  distribution_status: DistributionStatus;
  recommended_publish_slot: string;
  scheduled_time?: string | null;
  slot_reason?: string;
  recommended_platform_targets: PlatformTargetRecommendation[];
  selected_platform_target?: PlatformTarget | null;
  selected_title_variant: string;
  selected_description_variant: string;
  selected_tag_variant: string[];
  distribution_blockers: string[];
  distribution_warnings: string[];
  distribution_rationale: string;
  event_type_label?: EventTypeLabel;
  distribution_repeat_risk_score?: number;
  distribution_variant_quality_score?: number;
  platform_fit_score?: number;
  distribution_penalties?: Record<string, number>;
  publish_readiness_score?: number;
  render_qc_score?: number;
  metadata_safety_score?: number;
  freshness_score?: number;
  hold_reason?: string;
  key_warning_or_blocker?: string;
  can_revisit_later?: boolean;
  prior_distribution_count?: number;
  prior_selected_title_variant?: string;
}

export interface DistributionManifest {
  distribution_manifest_version: string;
  total_entries: number;
  ready_for_distribution_count: number;
  ready_for_distribution_with_warnings_count: number;
  held_for_rotation_count: number;
  held_for_quality_count: number;
  already_distributed_count: number;
  blocked_from_distribution_count: number;
  top_distribution_candidates: DistributionEntry[];
  distribution_entries: DistributionEntry[];
  held_entries: DistributionEntry[];
  candidate_distribution_support?: CandidateDistributionSupport[];
  summary_stats: Record<string, unknown>;
  blockers?: { reason: string }[];
  honest_limits?: string;
  truth_source?: TruthSource;
  truth_confidence_class?: TruthConfidenceClass;
  truth_fallback_reason?: string | null;
  strict_real_mode_blocked?: boolean;
}

export interface CandidateDistributionSupport {
  candidate_key: string;
  distribution_attempt_count: number;
  distribution_priority_score: number;
  distribution_freshness_score: number;
  distribution_repeat_risk_score: number;
  distribution_variant_quality_score: number;
  distribution_status: DistributionStatus;
  distribution_rationale: string;
}

export interface MetadataVariantSet {
  candidate_key: string;
  delivery_bundle_id: string;
  event_type_label?: EventTypeLabel;
  title_variants: string[];
  description_variants: string[];
  tag_variants: string[][];
  metadata_variant_quality_score?: number;
  selected_title_variant?: string;
  selected_description_variant?: string;
  selected_tag_variant?: string[];
  truth_safe_label?: string;
  safe_wording_status?: 'truth_safe' | 'limited' | 'blocked';
  blockers?: string[];
  warnings?: string[];
  rationale?: string;
}

export interface MetadataVariantsSummary {
  metadata_variant_sets: MetadataVariantSet[];
  summary_stats: Record<string, unknown>;
  blockers?: { reason: string }[];
  honest_limits?: string;
}

export interface DistributionHistoryEntry {
  distribution_entry_id: string;
  candidate_key: string;
  delivery_bundle_id?: string;
  selected_title_variant: string;
  platform_target: PlatformTarget;
  distribution_status: DistributionStatus;
  scheduled_time?: string | null;
  executed_time?: string | null;
  history_reason?: string;
  warnings?: string[];
  blockers?: string[];
  publish_upload_status?: string;
  result_summary?: Record<string, unknown>;
}

export interface DistributionHistorySummary {
  distribution_history_entries: DistributionHistoryEntry[];
  summary_stats: Record<string, unknown>;
  blockers?: { reason: string }[];
  honest_limits?: string;
}

export interface ClipQueryIntent {
  intent_type?: string;
  intent_label: string;
  requested_event_types: string[];
  actor_focus?: string | null;
  phase?: string | null;
  minute_threshold?: number | null;
  ordinal_reference?: number | null;
  wants_all: boolean;
  wants_best: boolean;
  confidence: 'high' | 'medium' | 'low';
  reasons: string[];
  limitations: string[];
  expanded_terms?: string[];
  generation_enabled?: boolean;
  upgrade_prompt_reason?: string | null;
}

export interface ClipQueryMatch {
  candidate_key: string;
  score: number;
  confidence: 'high' | 'medium' | 'low';
  match_reasons: string[];
  limitations: string[];
  source_start_sec?: number;
  source_end_sec?: number;
  event_label?: string;
}

export interface ClipQueryResponse {
  job_id: string;
  query: string;
  normalized_query: string;
  intent: ClipQueryIntent;
  results: ClipQueryMatch[];
  summary: {
    overall_confidence: 'high' | 'medium' | 'low';
    result_count: number;
    strong_match_count: number;
    message: string;
    fallback_reason?: string;
  };
  suggested_actions?: Array<{
    action_type: string;
    label: string;
    description: string;
    enabled: boolean;
  }>;
  suggestion_chips?: string[];
  honest_message?: string;
}

export interface PipelineStatus {
  stage: PipelineStage;
  status: 'pending' | 'running' | 'complete' | 'failed';
  label: string;
  progress?: number;
  warnings?: string[];
  errors?: string[];
}

export interface OperatorDashboardSummary {
  total_jobs: number;
  processing_jobs: number;
  completed_jobs: number;
  failed_jobs: number;
  pending_review_jobs: number;
  total_clips_generated: number;
  total_clips_exported: number;
  recent_jobs: Job[];
}

// ─── Filter & Sort Types ──────────────────────────────────────
export type ClipSortMode =
  | 'export_priority'
  | 'qc_score'
  | 'qc_score_v2'
  | 'event_type'
  | 'duration'
  | 'caption_mode'
  | 'status';

export type DistributionSortMode =
  | 'priority_desc'
  | 'newest_first'
  | 'publish_slot'
  | 'distribution_status';

export interface ClipFilters {
  search: string;
  status: ClipStatus | 'all' | 'ready' | 'warning' | 'blocked' | 'suppressed';
  eventType: EventTypeLabel | 'all';
  captionMode: CaptionModeLabel | 'all';
  minQcScore: number | null;
  durationRange: [number, number] | null;
  showBlocked: boolean;
  showSuppressed: boolean;
  showWarnings: boolean;
}

export interface DistributionFilters {
  search: string;
  status:
    | DistributionStatus
    | 'all'
    | 'ready'
    | 'ready_with_warnings'
    | 'held_rotation'
    | 'held_quality'
    | 'already_distributed'
    | 'blocked';
}

// ─── UI Config / Settings ────────────────────────────────────
export interface UIConfig {
  apiBaseUrl: string;
  previewMode: boolean;
  autoplayEnabled: boolean;
  clipGridDensity: 'compact' | 'normal' | 'detailed';
  defaultSortMode: ClipSortMode;
  showBlockedByDefault: boolean;
  showSuppressedByDefault: boolean;
  downloadEnabled: boolean;
  darkMode: boolean;
  autoplay_preview_enabled?: boolean;
  hover_preview_enabled?: boolean;
  preview_muted_by_default?: boolean;
  preview_loop_enabled?: boolean;
  show_truth_badges?: boolean;
  show_integrity_badges?: boolean;
}

// ─── API Response Wrappers ────────────────────────────────────
export interface ApiResponse<T> {
  data: T;
  error?: string;
  warnings?: string[];
}

// ─── Status Chip Config ───────────────────────────────────────
export const STATUS_CHIP_CONFIG: Record<string, { label: string; color: string; icon: string }> = {
  ready_for_export: { label: 'Ready', color: 'bg-emerald-600', icon: 'check' },
  ready_for_export_with_warnings: { label: 'Warnings', color: 'bg-amber-600', icon: 'alert' },
  blocked_from_export: { label: 'Blocked', color: 'bg-red-600', icon: 'x' },
  suppressed_from_export: { label: 'Suppressed', color: 'bg-slate-600', icon: 'eye-off' },
  render_succeeded: { label: 'Rendered', color: 'bg-emerald-600', icon: 'check' },
  render_succeeded_with_warnings: { label: 'Render Warn', color: 'bg-amber-600', icon: 'alert' },
  render_failed: { label: 'Render Failed', color: 'bg-red-600', icon: 'x' },
  render_skipped_blocked: { label: 'Skipped (Blocked)', color: 'bg-slate-600', icon: 'ban' },
  render_skipped_suppressed: { label: 'Skipped (Suppressed)', color: 'bg-slate-500', icon: 'eye-off' },
  processing: { label: 'Processing', color: 'bg-blue-600', icon: 'loader' },
  running: { label: 'Running', color: 'bg-blue-600', icon: 'loader' },
  complete: { label: 'Complete', color: 'bg-emerald-600', icon: 'check-circle' },
  failed: { label: 'Failed', color: 'bg-red-600', icon: 'x-circle' },
  queued: { label: 'Queued', color: 'bg-slate-600', icon: 'clock' },
  recoverable_interrupted: { label: 'Interrupted', color: 'bg-amber-600', icon: 'rotate-ccw' },
  ready_for_distribution: { label: 'Ready Next', color: 'bg-emerald-600', icon: 'send' },
  ready_for_distribution_with_warnings: { label: 'Ready Warn', color: 'bg-amber-600', icon: 'alert' },
  held_for_rotation: { label: 'Held Rotation', color: 'bg-sky-700', icon: 'pause' },
  held_for_quality: { label: 'Held Quality', color: 'bg-orange-700', icon: 'pause-circle' },
  already_distributed: { label: 'Distributed', color: 'bg-slate-600', icon: 'history' },
  blocked_from_distribution: { label: 'Blocked', color: 'bg-red-600', icon: 'ban' },
};

// ─── Event Type Labels (User-friendly) ────────────────────────
export const EVENT_TYPE_LABELS: Record<EventTypeLabel, string> = {
  likely_shot_like_action: 'Shot',
  likely_cross_like_delivery: 'Cross',
  likely_cutback_or_final_pass: 'Cutback',
  likely_dribble_breakthrough: 'Dribble',
  likely_scramble_box_action: 'Scramble',
  likely_save_like_aftermath: 'Save',
  likely_clearance_or_reset_touch: 'Clearance',
  unresolved_or_ambiguous_action: 'Unresolved',
};

export const PLATFORM_TARGET_LABELS: Record<PlatformTarget, string> = {
  youtube_shorts: 'YouTube Shorts',
  tiktok_vertical: 'TikTok Vertical',
  instagram_reels: 'Instagram Reels',
};

// ─── Caption Mode Labels (User-friendly) ──────────────────────
export const CAPTION_MODE_LABELS: Record<CaptionModeLabel, string> = {
  single_hook_caption: 'Single Hook',
  two_stage_caption: 'Two Stage',
  minimal_reaction_caption: 'Minimal',
  commentary_light_caption: 'Commentary',
  text_suppressed_for_visual_clarity: 'Suppressed',
};
