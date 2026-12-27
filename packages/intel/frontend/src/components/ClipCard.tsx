'use client';

import type { ClipData } from '@/lib/types';
import { STATUS_CHIP_CONFIG, EVENT_TYPE_LABELS } from '@/lib/types';
import { humanizeEventTypeLabel } from '@/lib/mappers';
import { Film, Clock, AlertTriangle, CheckCircle2 } from 'lucide-react';
import HoverPreviewCard from './HoverPreviewCard';
import PreviewQualityBadges from './PreviewQualityBadges';

interface ClipCardProps {
  clip: ClipData;
  isSelected: boolean;
  onSelect: (key: string) => void;
}

export default function ClipCard({ clip, isSelected, onSelect }: ClipCardProps) {
  const chipConfig = STATUS_CHIP_CONFIG[clip.render_status] || STATUS_CHIP_CONFIG.render_failed;
  const eventTypeLabel = humanizeEventTypeLabel(clip.event_type);

  // Determine status chip styling
  const getChipClass = () => {
    if (clip.render_status === 'render_succeeded') return 'status-chip--success';
    if (clip.render_status === 'render_succeeded_with_warnings') return 'status-chip--warning';
    if (clip.render_status === 'render_failed') return 'status-chip--error';
    return 'status-chip--muted';
  };

  // Determine if degraded render
  const isDegraded = clip.render_state === 'render_degraded' || clip.render_warnings?.some(w => w.includes('fallback'));

  return (
    <button
      onClick={() => onSelect(clip.candidate_key)}
      className={`glass-card p-3 text-left w-full transition-all duration-200 group ${isSelected ? 'glass-card-active' : 'hover:border-[#ffffff]/[0.1]'
        }`}
    >
      {/* Thumbnail */}
      <div className="relative aspect-[9/16] bg-[#0a0a0f] rounded-xl border border-[#ffffff]/[0.06] mb-3 flex flex-col items-center justify-center overflow-hidden">
        <HoverPreviewCard clip={clip} enabled />
        <Film className="w-8 h-8 text-[#2a2a3e]" />
        <span className="text-[10px] text-[#3a3a4e] mt-1 font-mono">{clip.output_duration_sec.toFixed(1)}s</span>

        {/* Status Badge */}
        <span className={`absolute top-2 right-2 status-chip ${getChipClass()}`}>
          {chipConfig.label}
        </span>

        {/* Degraded Badge */}
        {isDegraded && (
          <span className="absolute top-2 left-2 badge--warning badge">
            Degraded
          </span>
        )}

        {/* QC Score Badge */}
        <div className="absolute bottom-2 left-2 right-2 flex items-center justify-between">
          <span className="px-2 py-1 rounded-lg bg-black/60 backdrop-blur-sm text-[10px] font-mono text-[#f0f0f8] font-semibold">
            QC {(clip.render_qc_score_v2 || clip.render_qc_score).toFixed(2)}
          </span>
          {clip.output_file_exists && (
            <span className="px-1.5 py-1 rounded-lg bg-emerald-500/20 text-[10px] text-emerald-400">
              <CheckCircle2 className="w-3 h-3" />
            </span>
          )}
        </div>
      </div>

      {/* Info */}
      <div className="space-y-2">
        {/* Key + Event Type */}
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-mono text-[#5a5a72] truncate">{clip.candidate_key}</span>
          <span className="text-[10px] px-2 py-0.5 rounded-md bg-indigo-500/10 text-indigo-400 font-medium border border-indigo-500/15">
            {eventTypeLabel}
          </span>
        </div>

        {/* Caption Text */}
        {clip.caption_text && clip.caption_mode !== 'text_suppressed_for_visual_clarity' && (
          <p className="text-xs text-[#a0a0b8] truncate font-medium leading-snug">&ldquo;{clip.caption_text}&rdquo;</p>
        )}

        {/* Metadata Row */}
        <div className="flex items-center gap-3 text-[10px] text-[#3a3a4e]">
          <span className="flex items-center gap-1">
            <Clock className="w-3 h-3" />
            {clip.output_duration_sec.toFixed(1)}s
          </span>
          {clip.audio_present && <span className="text-emerald-500">● Audio</span>}
          {clip.render_warnings && clip.render_warnings.length > 0 && (
            <span className="flex items-center gap-1 text-amber-500">
              <AlertTriangle className="w-3 h-3" />
              {clip.render_warnings.length}
            </span>
          )}
        </div>

        <PreviewQualityBadges clip={clip} compact />

        {/* Priority Bar */}
        <div className="pt-2 border-t border-[#ffffff]/[0.04]">
          <div className="flex items-center justify-between text-[10px]">
            <span className="text-[#3a3a4e]">Priority</span>
            <span className="text-[#5a5a72] font-medium">{(clip.export_priority_score * 100).toFixed(0)}%</span>
          </div>
          <div className="h-1 bg-[#0a0a0f] rounded-full overflow-hidden mt-1.5">
            <div
              className="h-full bg-gradient-to-r from-indigo-600 to-indigo-400 rounded-full"
              style={{ width: `${clip.export_priority_score * 100}%` }}
            />
          </div>
        </div>
      </div>
    </button>
  );
}
