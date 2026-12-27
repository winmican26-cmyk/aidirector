'use client';

import type { ClipData } from '@/lib/types';
import ClipCard from './ClipCard';

interface ClipGridProps {
  clips: ClipData[];
  selectedKey: string | null;
  onSelect: (key: string) => void;
  density?: 'compact' | 'normal' | 'detailed';
}

export default function ClipGrid({ clips, selectedKey, onSelect, density = 'normal' }: ClipGridProps) {
  if (clips.length === 0) {
    return (
      <div className="empty-state">
        <div className="empty-state__icon">📭</div>
        <h3 className="empty-state__title">No clips match your filters</h3>
        <p className="empty-state__desc">Try adjusting your filters or check blocked/suppressed clips below.</p>
      </div>
    );
  }

  const cols = density === 'compact' ? 'grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5'
    : density === 'detailed' ? 'grid-cols-1 md:grid-cols-2 lg:grid-cols-3'
      : 'grid-cols-2 md:grid-cols-3 lg:grid-cols-4';

  return (
    <div className={`grid ${cols} gap-3`}>
      {clips.map((clip) => (
        <ClipCard
          key={clip.candidate_key}
          clip={clip}
          isSelected={clip.candidate_key === selectedKey}
          onSelect={onSelect}
        />
      ))}
    </div>
  );
}
