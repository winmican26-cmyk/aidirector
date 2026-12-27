'use client';

import PlatformTargetChips from '@/components/PlatformTargetChips';
import { EVENT_TYPE_LABELS, type DistributionEntry } from '@/lib/types';

interface DistributionEntryCardProps {
  entry: DistributionEntry;
  selected?: boolean;
  onSelect?: () => void;
  emphasis?: 'top' | 'standard' | 'held' | 'history';
}

function statusTone(status: DistributionEntry['distribution_status']) {
  switch (status) {
    case 'ready_for_distribution':
      return 'status-chip--success';
    case 'ready_for_distribution_with_warnings':
      return 'status-chip--warning';
    case 'held_for_rotation':
      return 'status-chip--accent';
    case 'held_for_quality':
      return 'status-chip--warning';
    case 'already_distributed':
      return 'status-chip--muted';
    default:
      return 'status-chip--error';
  }
}

function humanize(value: string) {
  return value.replaceAll('_', ' ');
}

function formatPercent(value?: number) {
  return value == null ? 'N/A' : `${(value * 100).toFixed(0)}%`;
}

export default function DistributionEntryCard({
  entry,
  selected = false,
  onSelect,
  emphasis = 'standard',
}: DistributionEntryCardProps) {
  const leadReason =
    entry.hold_reason ||
    entry.key_warning_or_blocker ||
    entry.distribution_blockers[0] ||
    entry.distribution_warnings[0] ||
    entry.distribution_rationale;
  const isHeld = entry.distribution_status === 'held_for_rotation' || entry.distribution_status === 'held_for_quality';
  const isAlreadyDistributed = entry.distribution_status === 'already_distributed';

  return (
    <button
      type="button"
      onClick={onSelect}
      className={`glass-card w-full p-4 text-left transition ${selected ? 'glass-card-active' : ''} ${
        emphasis === 'top' ? 'ring-1 ring-emerald-400/20' : ''
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`status-chip ${statusTone(entry.distribution_status)}`}>{humanize(entry.distribution_status)}</span>
            <span className="badge badge--accent">{EVENT_TYPE_LABELS[entry.event_type_label || 'unresolved_or_ambiguous_action']}</span>
            {emphasis === 'top' ? <span className="badge badge--accent">Next up</span> : null}
            {isAlreadyDistributed && entry.prior_distribution_count ? (
              <span className="badge">Distributed {entry.prior_distribution_count}x</span>
            ) : null}
            {isHeld && entry.can_revisit_later ? <span className="badge">Can revisit later</span> : null}
          </div>

          <h3 className="mt-3 text-base font-semibold text-white">
            {entry.selected_title_variant || entry.candidate_key}
          </h3>
          <p className="mt-1 text-xs text-[#7b93ad]">
            {entry.candidate_key} • Publish slot {entry.recommended_publish_slot}
          </p>
        </div>

        <div className="min-w-[92px] text-right">
          <div className="text-xs uppercase tracking-[0.15em] text-[#5a5a72]">Priority</div>
          <div className="mt-1 text-2xl font-semibold text-white">{formatPercent(entry.distribution_priority_score)}</div>
        </div>
      </div>

      <div className="mt-4 grid gap-3 md:grid-cols-[1fr_auto] md:items-start">
        <div className="space-y-3">
          <p className="text-sm leading-relaxed text-[#bfd2e7]">
            {entry.selected_description_variant || 'No selected description yet.'}
          </p>

          <div className="flex flex-wrap gap-2">
            {entry.selected_tag_variant?.slice(0, 4).map((tag) => (
              <span key={tag} className="badge badge--accent">
                {tag}
              </span>
            ))}
          </div>

          <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-3 py-3">
            <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">
              {isHeld ? 'Hold reason' : isAlreadyDistributed ? 'Already distributed context' : 'Queue rationale'}
            </div>
            <p className="mt-2 text-sm leading-relaxed text-[#d7e6f5]">{leadReason}</p>
            {isAlreadyDistributed && entry.prior_selected_title_variant ? (
              <p className="mt-2 text-xs text-[#7b93ad]">
                Prior selected title: {entry.prior_selected_title_variant}
              </p>
            ) : null}
          </div>
        </div>

        <div className="space-y-3 md:w-[260px]">
          <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-3">
            <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">Platform Targets</div>
            <div className="mt-3">
              <PlatformTargetChips targets={entry.recommended_platform_targets} compact={emphasis !== 'top'} />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <Metric label="Variant quality" value={formatPercent(entry.distribution_variant_quality_score)} />
            <Metric label="Platform fit" value={formatPercent(entry.platform_fit_score)} />
          </div>
        </div>
      </div>

      {entry.distribution_warnings.length > 0 ? (
        <div className="mt-4 rounded-2xl border border-amber-400/20 bg-amber-400/10 px-3 py-2 text-xs text-amber-200">
          Warning: {entry.distribution_warnings[0]}
        </div>
      ) : null}

      {entry.distribution_blockers.length > 0 ? (
        <div className="mt-4 rounded-2xl border border-red-400/20 bg-red-400/10 px-3 py-2 text-xs text-red-200">
          Blocker: {entry.distribution_blockers[0]}
        </div>
      ) : null}
    </button>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-3 py-3">
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">{label}</div>
      <div className="mt-2 text-sm font-semibold text-white">{value}</div>
    </div>
  );
}
