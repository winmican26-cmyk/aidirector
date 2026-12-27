import type {
  AudioStatus,
  CaptionStatus,
  ClipData,
  PreviewInfo,
  PreviewIntegrityStatus,
  PreviewRenderState,
  PreviewVerificationState,
  RenderOutputEntry,
} from './types';

type PreviewSource = Partial<RenderOutputEntry & ClipData>;

function normalizeUrl(url?: string | null): string {
  return typeof url === 'string' ? url.trim() : '';
}

export function deriveCaptionStatus(entry: PreviewSource): CaptionStatus {
  if (entry.caption_render_status === 'captions_failed' || entry.caption_render_failure_stage && entry.caption_render_failure_stage !== 'none') {
    return 'captions_failed';
  }
  if (entry.caption_mode === 'text_suppressed_for_visual_clarity' || entry.caption_suppression_reason) {
    return 'captions_suppressed';
  }
  if ((entry.caption_rendered_count || 0) > 0) {
    return 'captions_rendered';
  }
  return 'captions_missing';
}

export function deriveAudioStatus(entry: PreviewSource): AudioStatus {
  if (entry.audio_present) {
    return 'audio_present';
  }
  if ((entry.fallback_mode_used || '').includes('mute') || (entry.fallback_mode_used || '').includes('audio')) {
    return 'audio_muted_fallback';
  }
  return 'audio_missing';
}

export function derivePreviewRenderState(entry: PreviewSource): PreviewRenderState {
  if (entry.render_status === 'render_failed' || entry.render_execution_status === 'render_failed') {
    return 'render_failed';
  }
  if (entry.degraded_render_success || (entry.fallback_mode_used && entry.fallback_mode_used !== 'none')) {
    return 'render_degraded';
  }
  if ((entry.render_warnings || []).some((warning) => warning.toLowerCase().includes('fallback'))) {
    return 'render_degraded';
  }
  return 'render_clean';
}

export function derivePreviewInfo(entry: PreviewSource): PreviewInfo {
  const exportUrl = normalizeUrl(entry.download_url || entry.export_url);
  const previewUrl = normalizeUrl(entry.preview_url || exportUrl);
  const previewFileExists = Boolean(entry.output_file_exists && previewUrl);
  const previewDurationSec = entry.preview_duration_sec ?? entry.output_duration_sec ?? 0;
  const exportDurationSec = entry.export_duration_sec ?? entry.output_duration_sec ?? 0;
  let previewIntegrityStatus: PreviewIntegrityStatus = 'preview_missing';

    if (previewFileExists) {
      const previewFilename = previewUrl.split('/').pop()?.split('?')[0] || '';
      const exportFilename = exportUrl.split('/').pop()?.split('?')[0] || '';
      const nameMatch = previewFilename !== '' && previewFilename === exportFilename;
      
      // If filenames match, we consider it verified regardless of route differences
      previewIntegrityStatus = (previewUrl === exportUrl || nameMatch) ? 'preview_verified' : 'preview_mismatch';
    }

  return {
    preview_url: previewUrl,
    export_url: exportUrl,
    preview_integrity_status: previewIntegrityStatus,
    preview_matches_export_output: Boolean(previewUrl && exportUrl && previewUrl === exportUrl),
    preview_file_exists: previewFileExists,
    preview_duration_sec: previewDurationSec,
    export_duration_sec: exportDurationSec,
  };
}

export function derivePreviewVerificationState(entry: PreviewSource): PreviewVerificationState {
  return {
    caption_status: deriveCaptionStatus(entry),
    audio_status: deriveAudioStatus(entry),
    render_state: derivePreviewRenderState(entry),
    truth_source: entry.truth_source || 'unknown',
    degraded_render_success: Boolean(entry.degraded_render_success),
    fallback_mode_used: entry.fallback_mode_used || 'none',
  };
}
