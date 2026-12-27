'use client';

import type { ClipData } from '@/lib/types';

interface PreviewQualityBadgesProps {
  clip: ClipData;
  compact?: boolean;
}

function humanize(value?: string | null) {
  return (value || 'unknown').replaceAll('_', ' ');
}

export default function PreviewQualityBadges({ clip, compact = false }: PreviewQualityBadgesProps) {
  const badges = [
    {
      key: 'cc',
      label:
        clip.caption_status === 'captions_rendered'
          ? 'CC'
          : clip.caption_status === 'captions_suppressed'
            ? 'CC Suppressed'
            : clip.caption_status === 'captions_failed'
              ? 'CC Failed'
              : 'CC Missing',
      tone:
        clip.caption_status === 'captions_rendered'
          ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-200'
          : 'border-amber-400/20 bg-amber-400/10 text-amber-100',
    },
    {
      key: 'audio',
      label:
        clip.audio_status === 'audio_present'
          ? 'Audio'
          : clip.audio_status === 'audio_muted_fallback'
            ? 'Audio Fallback'
            : 'Audio Missing',
      tone:
        clip.audio_status === 'audio_present'
          ? 'border-sky-400/20 bg-sky-400/10 text-sky-100'
          : 'border-amber-400/20 bg-amber-400/10 text-amber-100',
    },
    {
      key: 'render',
      label:
        clip.render_state === 'render_clean'
          ? 'Render Clean'
          : clip.render_state === 'render_degraded'
            ? 'Degraded'
            : 'Render Failed',
      tone:
        clip.render_state === 'render_clean'
          ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-100'
          : clip.render_state === 'render_degraded'
            ? 'border-amber-400/20 bg-amber-400/10 text-amber-100'
            : 'border-red-400/20 bg-red-400/10 text-red-100',
    },
    {
      key: 'fallback',
      label: clip.fallback_mode_used && clip.fallback_mode_used !== 'none' ? `Fallback: ${humanize(clip.fallback_mode_used)}` : 'No fallback',
      tone:
        clip.fallback_mode_used && clip.fallback_mode_used !== 'none'
          ? 'border-amber-400/20 bg-amber-400/10 text-amber-100'
          : 'border-[#ffffff]/[0.08] bg-[#ffffff]/[0.04] text-[#bfd2e7]',
    },
    {
      key: 'truth',
      label: humanize(clip.truth_source || 'unknown'),
      tone:
        clip.truth_source === 'real'
          ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-100'
          : clip.truth_source === 'fallback'
            ? 'border-amber-400/20 bg-amber-400/10 text-amber-100'
            : clip.truth_source === 'synthetic'
              ? 'border-red-400/20 bg-red-400/10 text-red-100'
              : clip.truth_source === 'reconstructed'
                ? 'border-slate-300/20 bg-slate-300/10 text-slate-100'
              : 'border-slate-400/20 bg-slate-400/10 text-slate-200',
    },
    {
      key: 'integrity',
      label:
        clip.preview_integrity_status === 'preview_verified'
          ? 'Preview verified'
          : clip.preview_integrity_status === 'preview_mismatch'
            ? 'Preview mismatch'
            : 'Preview missing',
      tone:
        clip.preview_integrity_status === 'preview_verified'
          ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-100'
          : clip.preview_integrity_status === 'preview_mismatch'
            ? 'border-red-400/20 bg-red-400/10 text-red-100'
            : 'border-slate-400/20 bg-slate-400/10 text-slate-200',
    },
  ];

  return (
    <div className="flex flex-wrap gap-2">
      {badges.map((badge) => (
        <span
          key={badge.key}
          className={`rounded-full border px-2.5 py-1 font-medium ${compact ? 'text-[10px]' : 'text-[11px]'} ${badge.tone}`}
        >
          {badge.label}
        </span>
      ))}
    </div>
  );
}
