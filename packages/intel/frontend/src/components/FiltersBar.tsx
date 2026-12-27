'use client';

import type { ClipFilters, ClipSortMode, EventTypeLabel, CaptionModeLabel } from '@/lib/types';
import { EVENT_TYPE_LABELS, CAPTION_MODE_LABELS } from '@/lib/types';
import { Search, Filter, X } from 'lucide-react';
import { useAuth } from '@/lib/AuthContext';

interface FiltersBarProps {
  filters: ClipFilters;
  sortMode: ClipSortMode;
  onFiltersChange: (filters: ClipFilters) => void;
  onSortChange: (mode: ClipSortMode) => void;
  onReset: () => void;
}

export default function FiltersBar({ filters, sortMode, onFiltersChange, onSortChange, onReset }: FiltersBarProps) {
  const { user } = useAuth();
  const isAdmin = user?.plan === 'ADMIN';

  const updateFilter = (updates: Partial<ClipFilters>) => {
    onFiltersChange({ ...filters, ...updates });
  };

  const sortOptions: { value: ClipSortMode; label: string }[] = [
    { value: 'export_priority', label: 'Export Priority' },
    { value: 'qc_score', label: 'QC Score' },
    { value: 'qc_score_v2', label: 'QC Score V2' },
    { value: 'event_type', label: 'Event Type' },
    { value: 'duration', label: 'Duration' },
    { value: 'status', label: 'Status' },
  ];

  return (
    <div className="space-y-3">
      {/* Search + Sort Row */}
      <div className="flex items-center gap-3">
        <div className="relative flex-1">
          <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-[#3a3a4e]" />
          <input
            type="text"
            placeholder="Search clips, events, captions..."
            value={filters.search}
            onChange={(e) => updateFilter({ search: e.target.value })}
            className="input pl-10"
          />
        </div>
        <select
          value={sortMode}
          onChange={(e) => onSortChange(e.target.value as ClipSortMode)}
          className="input--select input w-auto min-w-[160px]"
        >
          {sortOptions.map((opt) => (
            <option key={opt.value} value={opt.value} className="bg-[#0f0f17]">{opt.label}</option>
          ))}
        </select>
        <button onClick={onReset} className="btn--ghost btn" title="Reset filters">
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* Filter Chips Row */}
      <div className="flex items-center gap-2 flex-wrap">
        <Filter className="w-4 h-4 text-[#3a3a4e]" />

        {/* Status Filter */}
        {(['all', 'ready', 'warning', 'blocked', 'suppressed'] as const)
          .filter(status => {
            if (isAdmin) return true;
            return status === 'all' || status === 'ready';
          })
          .map((status) => (
          <button
            key={status}
            onClick={() => updateFilter({ status })}
            className={`filter-chip ${filters.status === status ? 'filter-chip--active' : 'filter-chip--inactive'}`}
          >
            {status === 'all' ? 'All' : status.charAt(0).toUpperCase() + status.slice(1)}
          </button>
        ))}

        {/* Event Type Filter */}
        <select
          value={filters.eventType}
          onChange={(e) => updateFilter({ eventType: e.target.value as EventTypeLabel | 'all' })}
          className="input--select input w-auto min-w-[160px] text-xs"
        >
          <option value="all" className="bg-[#0f0f17]">All Event Types</option>
          {Object.entries(EVENT_TYPE_LABELS).map(([key, label]) => (
            <option key={key} value={key} className="bg-[#0f0f17]">{label}</option>
          ))}
        </select>

        {/* Toggles - Admin Only */}
        {isAdmin && (
          <>
            <label className="flex items-center gap-2 text-[11px] text-[#5a5a72] cursor-pointer select-none">
              <div className={`toggle ${filters.showBlocked ? 'toggle--active' : ''}`}>
                <div className="toggle__knob" />
              </div>
              Show blocked
            </label>
            <label className="flex items-center gap-2 text-[11px] text-[#5a5a72] cursor-pointer select-none">
              <div className={`toggle ${filters.showSuppressed ? 'toggle--active' : ''}`}>
                <div className="toggle__knob" />
              </div>
              Show suppressed
            </label>
          </>
        )}
      </div>
    </div>
  );
}
