'use client';

import { PLATFORM_TARGET_LABELS, type PlatformTargetRecommendation } from '@/lib/types';

interface PlatformTargetChipsProps {
  targets: PlatformTargetRecommendation[];
  compact?: boolean;
}

export default function PlatformTargetChips({ targets, compact = false }: PlatformTargetChipsProps) {
  if (!targets.length) {
    return <span className="badge badge--accent">No platform target</span>;
  }

  return (
    <div className="flex flex-wrap gap-2">
      {targets.map((target) => (
        <div
          key={target.platform_target}
          className={`rounded-full border px-3 py-1.5 ${
            target.selected
              ? 'border-emerald-400/30 bg-emerald-400/12 text-emerald-100'
              : target.weak_fit
                ? 'border-amber-400/20 bg-amber-400/10 text-amber-100'
                : 'border-sky-400/20 bg-sky-400/10 text-sky-100'
          }`}
        >
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold">{PLATFORM_TARGET_LABELS[target.platform_target]}</span>
            <span
              className={`text-[10px] uppercase tracking-[0.15em] ${
                target.selected ? 'text-emerald-200' : target.weak_fit ? 'text-amber-200' : 'text-sky-200'
              }`}
            >
              {target.selected ? 'Selected' : target.recommended ? 'Recommended' : 'Optional'}
            </span>
          </div>
          {!compact && (target.fit_note || target.weak_fit) ? (
            <div className="mt-1 text-[11px] text-inherit/80">
              {target.fit_note || 'Platform fit is limited for this entry.'}
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}
