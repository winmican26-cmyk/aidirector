'use client';

import type { ClipData } from '@/lib/types';
import PreviewQualityBadges from './PreviewQualityBadges';
import HoverPreviewCard from './HoverPreviewCard';

interface PreviewStripProps {
  clips: ClipData[];
  selectedKey: string | null;
  onSelect: (key: string) => void;
  title?: string;
}

export default function PreviewStrip({ clips, selectedKey, onSelect, title = 'Quick Compare' }: PreviewStripProps) {
  if (clips.length === 0) {
    return null;
  }

  return (
    <div className="glass-card p-4">
      <div className="section-kicker">Preview Strip</div>
      <h3 className="mt-2 text-lg font-semibold text-white">{title}</h3>
      <p className="mt-1 text-sm text-[#7b93ad]">
        Compare nearby clips quickly without losing context or bouncing back through the full grid.
      </p>

      <div className="mt-4 flex gap-3 overflow-x-auto pb-2">
        {clips.map((clip) => (
          <button
            key={clip.candidate_key}
            type="button"
            onClick={() => onSelect(clip.candidate_key)}
            className={`min-w-[180px] w-[180px] rounded-2xl border p-2 text-left transition relative group ${
              selectedKey === clip.candidate_key
                ? 'border-sky-400/40 bg-[#07111f] shadow-[0_0_15px_rgba(56,189,248,0.15)] focus:ring-1 focus:ring-sky-400/50 outline-none'
                : 'border-[#ffffff]/[0.06] bg-[#07111f]/60 hover:border-[#ffffff]/[0.12] focus:ring-1 focus:ring-[#ffffff]/[0.15] outline-none'
            }`}
          >
            <div className="relative aspect-[9/16] rounded-xl overflow-hidden bg-[#0a0a0f] mb-2">
              <HoverPreviewCard clip={clip} enabled />
            </div>
            
            <div className="px-1 flex flex-col gap-1">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-mono font-semibold text-white truncate max-w-[100px]">{clip.candidate_key}</span>
                <span className="text-[10px] text-[#7b93ad] font-mono">{clip.output_duration_sec.toFixed(1)}s</span>
              </div>
              <div className="mt-0.5">
                <PreviewQualityBadges clip={clip} compact />
              </div>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}
