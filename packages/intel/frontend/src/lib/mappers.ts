// RG-6: Data mappers — normalize backend artifacts to frontend types
// Handles partial/missing fields gracefully (UI binding contract / Batch 110)
import type {
  ClipData,
  RenderOutputEntry,
  Job,
  ExportManifest,
  CandidateDistributionSupport,
  DistributionEntry,
  DistributionManifest,
  MetadataVariantSet,
  MetadataVariantsSummary,
  DistributionHistoryEntry,
  DistributionHistorySummary,
  DistributionFilters,
  DistributionSortMode,
  PlatformTarget,
  PlatformTargetRecommendation,
} from './types';
import {
  deriveAudioStatus,
  deriveCaptionStatus,
  derivePreviewInfo,
  derivePreviewRenderState,
} from './previewMapper';
import { normalizeJobStatus } from './jobState';

export function mapRenderOutputToClip(entry: RenderOutputEntry, overrides?: Partial<ClipData>): ClipData {
  const previewInfo = derivePreviewInfo(entry);
  return {
    candidate_key: entry.candidate_key || 'unknown',
    render_plan_id: entry.render_plan_id || '',
    execution_id: entry.execution_id || '',
    event_type: (entry as any).event_type || 'unresolved_or_ambiguous_action',
    caption_mode: (entry as any).caption_mode || 'text_suppressed_for_visual_clarity',
    caption_style: (entry as any).caption_style || 'minimal_clean',
    caption_text: (entry as any).caption_text,
    render_status: entry.render_execution_status || 'render_failed',
    export_status: deriveExportStatus(entry.render_execution_status),
    output_file_path: entry.output_file_path,
    download_url: (entry as any).download_url || '',
    output_file_exists: entry.output_file_exists,
    output_duration_sec: entry.output_duration_sec || 0,
    output_width: entry.output_width || 0,
    output_height: entry.output_height || 0,
    render_qc_score: entry.render_qc_score || 0,
    render_qc_score_v2: entry.render_qc_score_v2,
    export_priority_score: (entry as any).export_priority_score || 0,
    crop_strategy: (entry as any).crop_strategy || 'fallback_stable_crop',
    composition_strategy: (entry as any).composition_strategy || 'fallback_safe_composition',
    dynamic_crop_applied: entry.dynamic_crop_applied || false,
    audio_present: entry.audio_present || false,
    text_render_style: entry.text_render_style || 'none',
    render_blockers: entry.render_blockers || [],
    render_warnings: entry.render_warnings || [],
    visual_quality_flags: entry.visual_quality_flags || [],
    rationale: (entry as any).rationale || '',
    caption_expected_count: (entry as any).caption_expected_count || 0,
    caption_rendered_count: (entry as any).caption_rendered_count || 0,
    caption_render_status: (entry as any).caption_render_status || '',
    caption_render_failure_stage: (entry as any).caption_render_failure_stage || 'none',
    caption_render_warning: (entry as any).caption_render_warning || '',
    caption_suppression_reason: (entry as any).caption_suppression_reason || '',
    truth_source: (entry as any).truth_source || 'unknown',
    truth_confidence_class: (entry as any).truth_confidence_class || 'low_truth',
    truth_fallback_reason: (entry as any).truth_fallback_reason || null,
    strict_real_mode_blocked: Boolean((entry as any).strict_real_mode_blocked),
    preview_url: previewInfo.preview_url,
    poster_url: (entry as any).poster_url || '',
    export_url: previewInfo.export_url,
    preview_integrity_status: previewInfo.preview_integrity_status,
    preview_matches_export_output: previewInfo.preview_matches_export_output,
    preview_file_exists: previewInfo.preview_file_exists,
    preview_duration_sec: previewInfo.preview_duration_sec,
    export_duration_sec: previewInfo.export_duration_sec,
    caption_status: deriveCaptionStatus(entry),
    audio_status: deriveAudioStatus(entry),
    render_state: derivePreviewRenderState(entry),
    is_long_form: entry.candidate_key.includes('long_form') || (entry as any).is_long_form === true,
    variant: (entry as any).variant || '',
    ...overrides,
  };
}

export function mapExportManifestToClips(manifest: ExportManifest): ClipData[] {
  const clips: ClipData[] = [];

  for (const entry of manifest.top_valid_outputs || []) {
    clips.push(mapRenderOutputToClip(entry));
  }
  for (const entry of manifest.failed_outputs || []) {
    clips.push(mapRenderOutputToClip(entry));
  }

  return clips;
}

export function mapLongFormOutputsToClips(manifest: ExportManifest): ClipData[] {
  return (manifest.long_form_outputs || []).map((entry) =>
    mapRenderOutputToClip(entry, { is_long_form: true }),
  );
}

function deriveExportStatus(
  renderStatus: string | undefined,
): 'ready_for_export' | 'ready_for_export_with_warnings' | 'blocked_from_export' | 'suppressed_from_export' {
  switch (renderStatus) {
    case 'render_succeeded':
      return 'ready_for_export';
    case 'render_succeeded_with_warnings':
      return 'ready_for_export_with_warnings';
    case 'render_skipped_blocked':
      return 'blocked_from_export';
    case 'render_skipped_suppressed':
      return 'suppressed_from_export';
    default:
      return 'blocked_from_export';
  }
}

export function mapBackendJob(raw: Record<string, unknown>): Job {
  const durableStatus = safeStr(raw.durable_status);
  return {
    job_id: safeStr(raw.job_id, 'unknown'),
    title: safeStr(raw.title, raw.job_id as string || 'Untitled Job'),
    source_video_name: safeStr(raw.source_video_name, 'source_video.mp4'),
    source_video: safeStr(raw.source_video),
    source_video_path: safeStr(raw.source_video_path || raw.source_video),
    status: normalizeJobStatus(safeStr(raw.status), durableStatus),
    durable_status: durableStatus || safeStr(raw.status),
    created_at: safeStr(raw.created_at, ''),
    updated_at: safeStr(raw.updated_at, ''),
    started_at: safeStr(raw.started_at),
    finished_at: safeNullableStr(raw.finished_at),
    total_clips: safeNum(raw.total_clips),
    ready_clips: safeNum(raw.ready_clips, safeNum(raw.rendered_clips)),
    blocked_clips: safeNum(raw.blocked_clips, safeNum(raw.blocked_count)),
    suppressed_clips: safeNum(raw.suppressed_clips, safeNum(raw.suppressed_count)),
    warning_clips: safeNum(raw.warning_clips, safeNum(raw.warning_count)),
    pipeline_stage: safeEnum(raw.pipeline_stage, 'not_started'),
    progress_percent: safeNum(raw.progress_percent, 0),
    execution_mode: safeStr(raw.execution_mode),
    truth_stage_summary: safeRecord(raw.truth_stage_summary) as Job['truth_stage_summary'],
    truth_counts: safeRecord(raw.truth_counts) as Job['truth_counts'],
    product_safe_truth_state: safeEnum(raw.product_safe_truth_state, 'not_safe_for_claims') as Job['product_safe_truth_state'],
    user_visible_synthetic_present: Boolean(raw.user_visible_synthetic_present),
    retryable: Boolean(raw.retryable),
    retry_count: safeNum(raw.retry_count),
    last_error_code: safeNullableStr(raw.last_error_code),
    last_error_message: safeNullableStr(raw.last_error_message),
    warnings: safeStringArray(raw.warnings),
    blockers: safeStringArray(raw.blockers),
    plan: safeStr(raw.plan, 'FREE'),
  };
}


function safeStr(val: unknown, fallback = ''): string {
  return typeof val === 'string' ? val : fallback;
}

function safeNum(val: unknown, fallback = 0): number {
  const n = Number(val);
  return Number.isFinite(n) ? n : fallback;
}

function safeEnum(val: unknown, fallback: string): string {
  return typeof val === 'string' ? val : fallback;
}

// ─── Filter Helpers ──────────────────────────────────────────
export function filterClips(
  clips: ClipData[],
  filters: {
    search: string;
    status: string;
    eventType: string;
    showBlocked: boolean;
    showSuppressed: boolean;
  },
): ClipData[] {
  return clips.filter((clip) => {
    // Status filter
    if (filters.status !== 'all' && clip.export_status !== filters.status) {
      if (filters.status === 'ready' && !clip.export_status.startsWith('ready')) return false;
      if (filters.status === 'blocked' && clip.export_status !== 'blocked_from_export') return false;
      if (filters.status === 'suppressed' && clip.export_status !== 'suppressed_from_export') return false;
      if (filters.status === 'warning' && clip.export_status !== 'ready_for_export_with_warnings') return false;
    }

    // Blocked/suppressed visibility
    if (!filters.showBlocked && clip.export_status === 'blocked_from_export') return false;
    if (!filters.showSuppressed && clip.export_status === 'suppressed_from_export') return false;

    // Event type filter
    if (filters.eventType !== 'all' && clip.event_type !== filters.eventType) return false;

    // Search
    if (filters.search) {
      const q = filters.search.toLowerCase();
      const haystack = `${clip.candidate_key} ${clip.event_type} ${clip.caption_text || ''} ${clip.rationale || ''}`.toLowerCase();
      if (!haystack.includes(q)) return false;
    }

    return true;
  });
}

export function sortClips(clips: ClipData[], sortMode: string): ClipData[] {
  const sorted = [...clips];
  switch (sortMode) {
    case 'export_priority':
      return sorted.sort((a, b) => b.export_priority_score - a.export_priority_score);
    case 'qc_score':
      return sorted.sort((a, b) => b.render_qc_score - a.render_qc_score);
    case 'qc_score_v2':
      return sorted.sort((a, b) => (b.render_qc_score_v2 || b.render_qc_score) - (a.render_qc_score_v2 || a.render_qc_score));
    case 'event_type':
      return sorted.sort((a, b) => a.event_type.localeCompare(b.event_type));
    case 'duration':
      return sorted.sort((a, b) => b.output_duration_sec - a.output_duration_sec);
    case 'status':
      return sorted.sort((a, b) => a.export_status.localeCompare(b.export_status));
    default:
      return sorted.sort((a, b) => b.export_priority_score - a.export_priority_score);
  }
}

export function mapDistributionEntry(raw: Record<string, unknown>): DistributionEntry {
  const distributionStatus = safeEnum(raw.distribution_status, 'blocked_from_distribution') as DistributionEntry['distribution_status'];
  const platformFitScore = safeNumOrUndefined(raw.platform_fit_score);
  const recommendedTargets = mapPlatformTargetRecommendations(
    raw.recommended_platform_targets,
    {
      weakFit: (platformFitScore ?? 0) < 0.45,
      selectedPlatformTarget: safePlatformTarget(safeNullableStr(raw.selected_platform_target)),
    },
  );
  const blockers = safeStringArray(raw.distribution_blockers);
  const warnings = safeStringArray(raw.distribution_warnings);
  const holdReason = deriveHoldReason(distributionStatus, blockers, warnings);

  return {
    distribution_entry_id: safeStr(raw.distribution_entry_id, safeStr(raw.candidate_key, 'dist_unknown')),
    candidate_key: safeStr(raw.candidate_key, 'unknown'),
    delivery_bundle_id: safeStr(raw.delivery_bundle_id),
    distribution_priority_score: safeNum(raw.distribution_priority_score),
    distribution_status: distributionStatus,
    recommended_publish_slot: safeStr(raw.recommended_publish_slot, 'hold'),
    scheduled_time: safeNullableStr(raw.scheduled_time),
    slot_reason: safeStr(raw.slot_reason),
    recommended_platform_targets: recommendedTargets,
    selected_platform_target: safePlatformTarget(safeNullableStr(raw.selected_platform_target)),
    selected_title_variant: safeStr(raw.selected_title_variant),
    selected_description_variant: safeStr(raw.selected_description_variant),
    selected_tag_variant: safeStringArray(raw.selected_tag_variant),
    distribution_blockers: blockers,
    distribution_warnings: warnings,
    distribution_rationale: safeStr(raw.distribution_rationale, 'Distribution details unavailable.'),
    event_type_label: safeEnum(raw.event_type_label, 'unresolved_or_ambiguous_action') as DistributionEntry['event_type_label'],
    distribution_repeat_risk_score: safeNumOrUndefined(raw.distribution_repeat_risk_score),
    distribution_variant_quality_score: safeNumOrUndefined(raw.distribution_variant_quality_score),
    platform_fit_score: platformFitScore,
    distribution_penalties: mapNumericRecord(raw.distribution_penalties),
    publish_readiness_score: safeNumOrUndefined(raw.publish_readiness_score),
    render_qc_score: safeNumOrUndefined(raw.render_qc_score),
    metadata_safety_score: safeNumOrUndefined(raw.metadata_safety_score),
    freshness_score: safeNumOrUndefined(raw.freshness_score),
    hold_reason: holdReason,
    key_warning_or_blocker: blockers[0] || warnings[0] || '',
    can_revisit_later: distributionStatus !== 'blocked_from_distribution' && distributionStatus !== 'already_distributed',
  };
}

export function mapDistributionManifest(raw: Record<string, unknown>): DistributionManifest {
  const entries = safeRecordArray(raw.distribution_entries).map(mapDistributionEntry);
  const heldEntries = safeRecordArray(raw.held_entries).map(mapDistributionEntry);
  const topCandidates = safeRecordArray(raw.top_distribution_candidates).map(mapDistributionEntry);
  return {
    distribution_manifest_version: safeStr(raw.distribution_manifest_version, '1.0'),
    total_entries: safeNum(raw.total_entries, entries.length),
    ready_for_distribution_count: safeNum(
      raw.ready_for_distribution_count,
      entries.filter((entry) => entry.distribution_status === 'ready_for_distribution').length,
    ),
    ready_for_distribution_with_warnings_count: safeNum(
      raw.ready_for_distribution_with_warnings_count,
      entries.filter((entry) => entry.distribution_status === 'ready_for_distribution_with_warnings').length,
    ),
    held_for_rotation_count: safeNum(
      raw.held_for_rotation_count,
      entries.filter((entry) => entry.distribution_status === 'held_for_rotation').length,
    ),
    held_for_quality_count: safeNum(
      raw.held_for_quality_count,
      entries.filter((entry) => entry.distribution_status === 'held_for_quality').length,
    ),
    already_distributed_count: safeNum(
      raw.already_distributed_count,
      entries.filter((entry) => entry.distribution_status === 'already_distributed').length,
    ),
    blocked_from_distribution_count: safeNum(
      raw.blocked_from_distribution_count,
      entries.filter((entry) => entry.distribution_status === 'blocked_from_distribution').length,
    ),
    top_distribution_candidates: topCandidates,
    distribution_entries: entries,
    held_entries: heldEntries.length > 0 ? heldEntries : entries.filter((entry) => entry.distribution_status.startsWith('held_for_')),
    candidate_distribution_support: safeRecordArray(raw.candidate_distribution_support).map(mapCandidateDistributionSupport),
    summary_stats: safeRecord(raw.summary_stats),
    blockers: safeReasonArray(raw.blockers),
    honest_limits: safeStr(raw.honest_limits),
    truth_source: safeEnum(raw.truth_source, 'unknown') as DistributionManifest['truth_source'],
    truth_confidence_class: safeEnum(raw.truth_confidence_class, 'low_truth') as DistributionManifest['truth_confidence_class'],
    truth_fallback_reason: safeNullableStr(raw.truth_fallback_reason),
    strict_real_mode_blocked: Boolean(raw.strict_real_mode_blocked),
  };
}

export function mapMetadataVariantSet(raw: Record<string, unknown>): MetadataVariantSet {
  const blockers = safeStringArray(raw.blockers);
  const warnings = safeStringArray(raw.warnings);
  return {
    candidate_key: safeStr(raw.candidate_key, 'unknown'),
    delivery_bundle_id: safeStr(raw.delivery_bundle_id),
    event_type_label: safeEnum(raw.event_type_label, 'unresolved_or_ambiguous_action') as MetadataVariantSet['event_type_label'],
    title_variants: safeStringArray(raw.title_variants),
    description_variants: safeStringArray(raw.description_variants),
    tag_variants: safeNestedStringArray(raw.tag_variants),
    metadata_variant_quality_score: safeNumOrUndefined(raw.metadata_variant_quality_score),
    selected_title_variant: safeStr(raw.selected_title_variant),
    selected_description_variant: safeStr(raw.selected_description_variant),
    selected_tag_variant: safeStringArray(raw.selected_tag_variant),
    truth_safe_label: blockers.length > 0 ? 'Blocked' : warnings.length > 0 ? 'Safe with warnings' : 'Truth-safe',
    safe_wording_status: blockers.length > 0 ? 'blocked' : warnings.length > 0 ? 'limited' : 'truth_safe',
    blockers,
    warnings,
    rationale: safeStr(raw.rationale),
  };
}

export function mapMetadataVariantsSummary(raw: Record<string, unknown>): MetadataVariantsSummary {
  return {
    metadata_variant_sets: safeRecordArray(raw.metadata_variant_sets).map(mapMetadataVariantSet),
    summary_stats: safeRecord(raw.summary_stats),
    blockers: safeReasonArray(raw.blockers),
    honest_limits: safeStr(raw.honest_limits),
  };
}

export function mapDistributionHistoryEntry(raw: Record<string, unknown>): DistributionHistoryEntry {
  const resultSummary = safeRecord(raw.result_summary);
  return {
    distribution_entry_id: safeStr(raw.distribution_entry_id, 'unknown'),
    candidate_key: safeStr(raw.candidate_key, 'unknown'),
    delivery_bundle_id: safeStr(raw.delivery_bundle_id),
    selected_title_variant: safeStr(raw.selected_title_variant),
    platform_target: safeEnum(raw.platform_target, 'youtube_shorts') as DistributionHistoryEntry['platform_target'],
    distribution_status: safeEnum(raw.distribution_status, 'blocked_from_distribution') as DistributionHistoryEntry['distribution_status'],
    scheduled_time: safeNullableStr(raw.scheduled_time),
    executed_time: safeNullableStr(raw.executed_time),
    history_reason: safeStr(raw.history_reason),
    warnings: safeStringArray(resultSummary.distribution_warnings),
    blockers: safeStringArray(resultSummary.distribution_blockers),
    publish_upload_status: safeStr(resultSummary.publish_upload_status),
    result_summary: resultSummary,
  };
}

export function mapDistributionHistorySummary(raw: Record<string, unknown>): DistributionHistorySummary {
  return {
    distribution_history_entries: safeRecordArray(raw.distribution_history_entries).map(mapDistributionHistoryEntry),
    summary_stats: safeRecord(raw.summary_stats),
    blockers: safeReasonArray(raw.blockers),
    honest_limits: safeStr(raw.honest_limits),
  };
}

export function filterDistributionEntries(
  entries: DistributionEntry[],
  filters: DistributionFilters,
): DistributionEntry[] {
  return entries.filter((entry) => {
    if (filters.status !== 'all') {
      if (filters.status === 'ready' && entry.distribution_status !== 'ready_for_distribution') return false;
      if (filters.status === 'ready_with_warnings' && entry.distribution_status !== 'ready_for_distribution_with_warnings') return false;
      if (filters.status === 'held_rotation' && entry.distribution_status !== 'held_for_rotation') return false;
      if (filters.status === 'held_quality' && entry.distribution_status !== 'held_for_quality') return false;
      if (filters.status === 'already_distributed' && entry.distribution_status !== 'already_distributed') return false;
      if (filters.status === 'blocked' && entry.distribution_status !== 'blocked_from_distribution') return false;
      if (
        !['ready', 'ready_with_warnings', 'held_rotation', 'held_quality', 'already_distributed', 'blocked'].includes(filters.status) &&
        entry.distribution_status !== filters.status
      ) return false;
    }

    if (filters.search) {
      const q = filters.search.toLowerCase();
      const haystack = [
        entry.candidate_key,
        entry.selected_title_variant,
        entry.selected_description_variant,
        entry.distribution_rationale,
        ...(entry.recommended_platform_targets || []),
      ].join(' ').toLowerCase();
      if (!haystack.includes(q)) return false;
    }

    return true;
  });
}

export function sortDistributionEntries(entries: DistributionEntry[], sortMode: DistributionSortMode): DistributionEntry[] {
  const sorted = [...entries];
  switch (sortMode) {
    case 'priority_desc':
      return sorted.sort((a, b) => b.distribution_priority_score - a.distribution_priority_score);
    case 'newest_first':
      return sorted.sort((a, b) => (b.scheduled_time || '').localeCompare(a.scheduled_time || ''));
    case 'publish_slot':
      return sorted.sort((a, b) => a.recommended_publish_slot.localeCompare(b.recommended_publish_slot));
    case 'distribution_status':
      return sorted.sort((a, b) => a.distribution_status.localeCompare(b.distribution_status));
    default:
      return sorted.sort((a, b) => b.distribution_priority_score - a.distribution_priority_score);
  }
}

export function mapCandidateDistributionSupport(raw: Record<string, unknown>): CandidateDistributionSupport {
  return {
    candidate_key: safeStr(raw.candidate_key, 'unknown'),
    distribution_attempt_count: safeNum(raw.distribution_attempt_count),
    distribution_priority_score: safeNum(raw.distribution_priority_score),
    distribution_freshness_score: safeNum(raw.distribution_freshness_score),
    distribution_repeat_risk_score: safeNum(raw.distribution_repeat_risk_score),
    distribution_variant_quality_score: safeNum(raw.distribution_variant_quality_score),
    distribution_status: safeEnum(raw.distribution_status, 'blocked_from_distribution') as CandidateDistributionSupport['distribution_status'],
    distribution_rationale: safeStr(raw.distribution_rationale),
  };
}

function safeNullableStr(val: unknown): string | null | undefined {
  if (val === null) return null;
  return typeof val === 'string' ? val : undefined;
}

function safeNumOrUndefined(val: unknown): number | undefined {
  const n = Number(val);
  return Number.isFinite(n) ? n : undefined;
}

function mapNumericRecord(val: unknown): Record<string, number> | undefined {
  if (!val || typeof val !== 'object' || Array.isArray(val)) {
    return undefined;
  }
  const result: Record<string, number> = {};
  for (const [key, value] of Object.entries(val as Record<string, unknown>)) {
    const num = safeNumOrUndefined(value);
    if (num != null) {
      result[key] = num;
    }
  }
  return Object.keys(result).length > 0 ? result : undefined;
}

function safeStringArray(val: unknown): string[] {
  return Array.isArray(val) ? val.filter((item): item is string => typeof item === 'string') : [];
}

function safeNestedStringArray(val: unknown): string[][] {
  return Array.isArray(val)
    ? val.map((item) => (Array.isArray(item) ? item.filter((v): v is string => typeof v === 'string') : [])).filter((item) => item.length > 0)
    : [];
}

function safeRecord(val: unknown): Record<string, unknown> {
  return val && typeof val === 'object' && !Array.isArray(val) ? val as Record<string, unknown> : {};
}

function safeRecordArray(val: unknown): Record<string, unknown>[] {
  return Array.isArray(val) ? val.filter((item): item is Record<string, unknown> => !!item && typeof item === 'object' && !Array.isArray(item)) : [];
}

function safeReasonArray(val: unknown): { reason: string }[] {
  return safeRecordArray(val).map((item) => ({ reason: safeStr(item.reason, 'unknown') }));
}

function mapPlatformTargetRecommendations(
  val: unknown,
  options?: {
    weakFit?: boolean;
    selectedPlatformTarget?: PlatformTarget | null;
  },
): PlatformTargetRecommendation[] {
  if (!Array.isArray(val)) {
    return [];
  }

  const recommendations: PlatformTargetRecommendation[] = [];
  for (const item of val) {
    if (typeof item === 'string') {
      const platform = safePlatformTarget(item);
      if (!platform) continue;
      recommendations.push({
        platform_target: platform,
        recommended: true,
        selected: options?.selectedPlatformTarget === platform,
        weak_fit: options?.weakFit || false,
        fit_note: options?.weakFit ? 'Limited fit for this clip' : undefined,
      });
      continue;
    }

    if (item && typeof item === 'object' && !Array.isArray(item)) {
      const record = item as Record<string, unknown>;
      const platform = safePlatformTarget(record.platform_target ?? record.target);
      if (!platform) continue;
      recommendations.push({
        platform_target: platform,
        recommended: record.recommended !== false,
        selected: Boolean(record.selected) || options?.selectedPlatformTarget === platform,
        weak_fit: Boolean(record.weak_fit ?? options?.weakFit),
        fit_note: safeStr(record.fit_note, options?.weakFit ? 'Limited fit for this clip' : ''),
        fit_score: safeNumOrUndefined(record.fit_score),
      });
    }
  }
  return recommendations;
}

function safePlatformTarget(val: unknown): PlatformTarget | null {
  if (val === 'youtube_shorts' || val === 'tiktok_vertical' || val === 'instagram_reels') {
    return val;
  }
  return null;
}

function deriveHoldReason(
  status: DistributionEntry['distribution_status'],
  blockers: string[],
  warnings: string[],
): string {
  if (status === 'held_for_rotation') {
    return blockers[0] || warnings[0] || 'Held to reduce repetition and preserve queue variety.';
  }
  if (status === 'held_for_quality') {
    return blockers[0] || warnings[0] || 'Held until quality thresholds are stronger.';
  }
  if (status === 'already_distributed') {
    return blockers[0] || warnings[0] || 'Already distributed recently.';
  }
  if (status === 'blocked_from_distribution') {
    return blockers[0] || warnings[0] || 'Blocked from distribution.';
  }
  return warnings[0] || blockers[0] || '';
}

export function humanizeEventTypeLabel(label?: string): string {
  switch (label) {
    case 'likely_goal_moment':
      return 'Goal Chance';
    case 'likely_save_like_aftermath':
      return 'Save';
    case 'likely_dribble_breakthrough':
      return 'Dribble';
    case 'likely_cutback_or_final_pass':
      return 'Final Pass';
    case 'likely_scramble_box_action':
      return 'Scramble';
    case 'likely_cross_like_delivery':
      return 'Cross';
    case 'key_moment_fallback':
      return 'Key Moment';
    default:
      return 'Moment';
  }
}
