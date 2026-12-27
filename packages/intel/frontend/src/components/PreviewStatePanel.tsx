'use client';

import type { ClipData } from '@/lib/types';

interface PreviewStatePanelProps {
  clip: ClipData;
}

function valueOrFallback(value?: string | number | boolean | null) {
  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No';
  }
  if (value === null || value === undefined || value === '') {
    return 'Unavailable';
  }
  return String(value);
}

export default function PreviewStatePanel({ clip }: PreviewStatePanelProps) {
  return (
    <div className="glass-card p-4 space-y-3">
      <div>
        <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">Preview Verification</div>
        <h4 className="mt-2 text-base font-semibold text-white">Previewing final rendered output</h4>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <Metric label="Preview source path" value={valueOrFallback(clip.preview_url || clip.output_file_path)} />
        <Metric label="Export parity status" value={valueOrFallback(clip.preview_integrity_status)} />
        <Metric label="Preview matches export output" value={valueOrFallback(clip.preview_matches_export_output)} />
        <Metric label="Preview file exists" value={valueOrFallback(clip.preview_file_exists)} />
        <Metric label="Preview duration" value={valueOrFallback(`${clip.preview_duration_sec ?? clip.output_duration_sec ?? 0}s`)} />
        <Metric label="Export duration" value={valueOrFallback(`${clip.export_duration_sec ?? clip.output_duration_sec ?? 0}s`)} />
        <Metric label="Truth source" value={valueOrFallback(clip.truth_source)} />
        <Metric label="Caption expected count" value={valueOrFallback(clip.caption_expected_count)} />
        <Metric label="Caption rendered count" value={valueOrFallback(clip.caption_rendered_count)} />
        <Metric label="Audio present" value={valueOrFallback(clip.audio_present)} />
        <Metric label="Fallback mode" value={valueOrFallback(clip.fallback_mode_used)} />
        <Metric label="Degraded render success" value={valueOrFallback(clip.degraded_render_success)} />
        <Metric label="QC score" value={valueOrFallback((clip.render_qc_score_v2 || clip.render_qc_score).toFixed(3))} />
        <Metric label="Render status" value={valueOrFallback(clip.render_status)} />
      </div>

      {clip.preview_integrity_status === 'preview_mismatch' ? (
        <div className="rounded-2xl border border-red-400/20 bg-red-400/10 px-3 py-3 text-sm text-red-100">
          Preview and export mismatch is visible. This preview does not point at the same file as the export output.
        </div>
      ) : null}

      {clip.preview_integrity_status === 'preview_missing' ? (
        <div className="rounded-2xl border border-slate-400/20 bg-slate-400/10 px-3 py-3 text-sm text-slate-200">
          Preview unavailable. Missing preview state degrades cleanly without crashing the workspace.
        </div>
      ) : null}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-3">
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">{label}</div>
      <div className="mt-2 break-all text-sm font-medium text-[#d7e6f5]">{value}</div>
    </div>
  );
}
