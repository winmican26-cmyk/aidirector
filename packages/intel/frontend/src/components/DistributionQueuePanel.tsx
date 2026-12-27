'use client';

import { useEffect, useMemo, useState } from 'react';

import DistributionEntryCard from '@/components/DistributionEntryCard';
import DistributionHistoryPanel from '@/components/DistributionHistoryPanel';
import MetadataVariantsPanel from '@/components/MetadataVariantsPanel';
import PlatformTargetChips from '@/components/PlatformTargetChips';
import type {
  CandidateDistributionSupport,
  DistributionEntry,
  DistributionFilters,
  DistributionHistoryEntry,
  DistributionManifest,
  DistributionSortMode,
  MetadataVariantSet,
} from '@/lib/types';
import { filterDistributionEntries, sortDistributionEntries } from '@/lib/mappers';

interface DistributionQueuePanelProps {
  manifest: DistributionManifest;
  metadataVariants: MetadataVariantSet[];
  historyEntries: DistributionHistoryEntry[];
}

const DEFAULT_FILTERS: DistributionFilters = {
  search: '',
  status: 'all',
};

export default function DistributionQueuePanel({
  manifest,
  metadataVariants,
  historyEntries,
}: DistributionQueuePanelProps) {
  const [filters, setFilters] = useState<DistributionFilters>(DEFAULT_FILTERS);
  const [sortMode, setSortMode] = useState<DistributionSortMode>('priority_desc');
  const [selectedEntryId, setSelectedEntryId] = useState<string | null>(
    manifest.top_distribution_candidates[0]?.distribution_entry_id || manifest.distribution_entries[0]?.distribution_entry_id || null,
  );

  useEffect(() => {
    if (!selectedEntryId) {
      setSelectedEntryId(
        manifest.top_distribution_candidates[0]?.distribution_entry_id ||
          manifest.distribution_entries[0]?.distribution_entry_id ||
          null,
      );
    }
  }, [manifest.distribution_entries, manifest.top_distribution_candidates, selectedEntryId]);

  const entries = useMemo(
    () => sortDistributionEntries(filterDistributionEntries(manifest.distribution_entries, filters), sortMode),
    [manifest.distribution_entries, filters, sortMode],
  );

  const historyByEntryId = useMemo(() => {
    const grouped = new Map<string, DistributionHistoryEntry[]>();
    for (const item of historyEntries) {
      const key = item.distribution_entry_id || `${item.candidate_key}:${item.delivery_bundle_id || ''}`;
      const current = grouped.get(key) || [];
      current.push(item);
      grouped.set(key, current);
    }
    return grouped;
  }, [historyEntries]);

  const selectedEntryBase =
    entries.find((entry) => entry.distribution_entry_id === selectedEntryId) ||
    manifest.distribution_entries.find((entry) => entry.distribution_entry_id === selectedEntryId) ||
    null;

  const selectedEntry = selectedEntryBase
    ? augmentEntryWithHistory(selectedEntryBase, historyByEntryId.get(selectedEntryBase.distribution_entry_id) || [])
    : null;

  const selectedVariants =
    metadataVariants.find(
      (item) =>
        item.candidate_key === selectedEntry?.candidate_key &&
        item.delivery_bundle_id === selectedEntry?.delivery_bundle_id,
    ) || null;

  const selectedHistory = selectedEntry
    ? historyByEntryId.get(selectedEntry.distribution_entry_id) || historyEntries.filter((item) => item.candidate_key === selectedEntry.candidate_key)
    : [];

  const topCandidateIds = new Set(manifest.top_distribution_candidates.map((entry) => entry.distribution_entry_id));
  const topCandidates = entries
    .filter((entry) => topCandidateIds.has(entry.distribution_entry_id))
    .map((entry) => augmentEntryWithHistory(entry, historyByEntryId.get(entry.distribution_entry_id) || []));
  const readyWithWarningsEntries = entries
    .filter((entry) => entry.distribution_status === 'ready_for_distribution_with_warnings')
    .map((entry) => augmentEntryWithHistory(entry, historyByEntryId.get(entry.distribution_entry_id) || []));
  const heldRotationEntries = entries
    .filter((entry) => entry.distribution_status === 'held_for_rotation')
    .map((entry) => augmentEntryWithHistory(entry, historyByEntryId.get(entry.distribution_entry_id) || []));
  const heldQualityEntries = entries
    .filter((entry) => entry.distribution_status === 'held_for_quality')
    .map((entry) => augmentEntryWithHistory(entry, historyByEntryId.get(entry.distribution_entry_id) || []));
  const alreadyDistributedEntries = entries
    .filter((entry) => entry.distribution_status === 'already_distributed')
    .map((entry) => augmentEntryWithHistory(entry, historyByEntryId.get(entry.distribution_entry_id) || []));
  const blockedEntries = entries
    .filter((entry) => entry.distribution_status === 'blocked_from_distribution')
    .map((entry) => augmentEntryWithHistory(entry, historyByEntryId.get(entry.distribution_entry_id) || []));

  return (
    <div className="space-y-6">
      <div className="glass-card p-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="section-kicker">Distribution Queue</div>
            <h2 className="mt-2 text-xl font-semibold text-white">What should go out next?</h2>
            <p className="mt-1 text-sm text-[#7b93ad]">
              Review top candidates, held items, metadata variants, recommended platforms, and recent distribution history in one workspace.
            </p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <input
              className="input"
              placeholder="Search title, candidate, platform"
              value={filters.search}
              onChange={(event) => setFilters((prev) => ({ ...prev, search: event.target.value }))}
            />
            <select
              className="input input--select"
              value={filters.status}
              onChange={(event) => setFilters((prev) => ({ ...prev, status: event.target.value as DistributionFilters['status'] }))}
            >
              <option value="all">All statuses</option>
              <option value="ready">Ready for distribution</option>
              <option value="ready_with_warnings">Ready with warnings</option>
              <option value="held_rotation">Held for rotation</option>
              <option value="held_quality">Held for quality</option>
              <option value="already_distributed">Already distributed</option>
              <option value="blocked">Blocked</option>
            </select>
            <select
              className="input input--select"
              value={sortMode}
              onChange={(event) => setSortMode(event.target.value as DistributionSortMode)}
            >
              <option value="priority_desc">Priority descending</option>
              <option value="newest_first">Newest first</option>
              <option value="publish_slot">Publish slot</option>
              <option value="distribution_status">Distribution status</option>
            </select>
          </div>
        </div>

        <div className="mt-5 grid gap-3 md:grid-cols-3 xl:grid-cols-6">
          <SummaryStat label="Top candidates" value={manifest.top_distribution_candidates.length} tone="text-emerald-300" />
          <SummaryStat label="Held for rotation" value={manifest.held_for_rotation_count} tone="text-sky-300" />
          <SummaryStat label="Held for quality" value={manifest.held_for_quality_count} tone="text-amber-300" />
          <SummaryStat label="Already distributed" value={manifest.already_distributed_count} tone="text-slate-300" />
          <SummaryStat label="Blocked" value={manifest.blocked_from_distribution_count} tone="text-red-300" />
          <SummaryStat label="History entries" value={historyEntries.length} tone="text-[#bfd2e7]" />
        </div>

        {manifest.truth_source ? (
          <div className="mt-5 flex flex-wrap gap-2">
            <span className="badge">Truth: {manifest.truth_source.replaceAll('_', ' ')}</span>
            {manifest.truth_confidence_class ? (
              <span className="badge">{manifest.truth_confidence_class.replaceAll('_', ' ')}</span>
            ) : null}
            {manifest.strict_real_mode_blocked ? <span className="badge">Strict real blocked</span> : null}
          </div>
        ) : null}

        {manifest.truth_source && manifest.truth_source !== 'real' ? (
          <div className="mt-4 rounded-2xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-sm text-amber-100">
            <div className="text-[11px] uppercase tracking-[0.15em] text-amber-200/80">Truth warning</div>
            <p className="mt-2">
              This queue is being shown from a {manifest.truth_source.replaceAll('_', ' ')} state.
              {manifest.truth_fallback_reason ? ` ${manifest.truth_fallback_reason}` : ''}
            </p>
          </div>
        ) : null}
      </div>

      {entries.length === 0 ? (
        <div className="empty-state">
          <div className="empty-state__icon">⏳</div>
          <h3 className="empty-state__title">No distribution plan generated for this job yet.</h3>
          <p className="empty-state__desc">
            {manifest.blockers && manifest.blockers.length > 0
              ? manifest.blockers.map((item) => item.reason.replaceAll('_', ' ')).join(' • ')
              : 'Distribution planning has not been generated yet, or the current job has no distribution-ready entries.'}
          </p>
        </div>
      ) : (
        <div className="grid gap-6 xl:grid-cols-[1.2fr_0.8fr]">
          <div className="space-y-6">
            <Section
              title="Top Distribution Candidates"
              description="Strongest next-post queue entries with platform recommendations and selected copy."
              entries={topCandidates}
              selectedEntryId={selectedEntryId}
              onSelect={setSelectedEntryId}
              emphasis="top"
            />
            <Section
              title="Ready with Warnings"
              description="Ready to go, but worth a quick operator check before publishing."
              entries={readyWithWarningsEntries}
              selectedEntryId={selectedEntryId}
              onSelect={setSelectedEntryId}
            />
            <Section
              title="Held for Rotation"
              description="Held to preserve variety and reduce repetition, not hidden behind generic filters."
              entries={heldRotationEntries}
              selectedEntryId={selectedEntryId}
              onSelect={setSelectedEntryId}
              emphasis="held"
            />
            <Section
              title="Held for Quality"
              description="Held because quality or safety signals are not strong enough yet."
              entries={heldQualityEntries}
              selectedEntryId={selectedEntryId}
              onSelect={setSelectedEntryId}
              emphasis="held"
            />
            <Section
              title="Already Distributed"
              description="Visible so the queue state stays trustworthy and operators understand why these items are no longer on top."
              entries={alreadyDistributedEntries}
              selectedEntryId={selectedEntryId}
              onSelect={setSelectedEntryId}
              emphasis="history"
            />
            <Section
              title="Blocked from Distribution"
              description="Blocked entries surface key issues directly instead of forcing users to read raw JSON."
              entries={blockedEntries}
              selectedEntryId={selectedEntryId}
              onSelect={setSelectedEntryId}
            />
          </div>

          <div className="space-y-6">
            {selectedEntry ? (
              <div className="glass-card p-5 space-y-4">
                <div>
                  <div className="section-kicker">Distribution Inspector</div>
                  <h3 className="mt-2 text-lg font-semibold text-white">
                    {selectedEntry.selected_title_variant || selectedEntry.candidate_key}
                  </h3>
                  <p className="mt-1 text-sm text-[#7b93ad]">{selectedEntry.distribution_rationale}</p>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <InspectorMetric label="Distribution status" value={selectedEntry.distribution_status.replaceAll('_', ' ')} />
                  <InspectorMetric label="Priority score" value={`${(selectedEntry.distribution_priority_score * 100).toFixed(0)}%`} />
                  <InspectorMetric label="Publish slot" value={selectedEntry.recommended_publish_slot} />
                  <InspectorMetric label="Repeat risk" value={`${((selectedEntry.distribution_repeat_risk_score || 0) * 100).toFixed(0)}%`} />
                  <InspectorMetric label="Prior distribution count" value={String(selectedEntry.prior_distribution_count || 0)} />
                  <InspectorMetric
                    label="Selected metadata variant"
                    value={selectedEntry.selected_title_variant || 'No title variant selected'}
                  />
                </div>

                <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-4">
                  <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">Recommended platform targets</div>
                  <div className="mt-3">
                    <PlatformTargetChips targets={selectedEntry.recommended_platform_targets} />
                  </div>
                </div>

                {(selectedEntry.distribution_warnings.length > 0 || selectedEntry.distribution_blockers.length > 0) ? (
                  <div className="grid gap-3">
                    {selectedEntry.distribution_warnings.length > 0 ? (
                      <div className="rounded-2xl border border-amber-400/20 bg-amber-400/10 px-3 py-3 text-sm text-amber-100">
                        <div className="text-[11px] uppercase tracking-[0.15em] text-amber-200/80">Warnings</div>
                        <p className="mt-2">{selectedEntry.distribution_warnings.join(' • ')}</p>
                      </div>
                    ) : null}
                    {selectedEntry.distribution_blockers.length > 0 ? (
                      <div className="rounded-2xl border border-red-400/20 bg-red-400/10 px-3 py-3 text-sm text-red-100">
                        <div className="text-[11px] uppercase tracking-[0.15em] text-red-200/80">Blockers</div>
                        <p className="mt-2">{selectedEntry.distribution_blockers.join(' • ')}</p>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-4">
                  <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">Hold / revisit state</div>
                  <p className="mt-2 text-sm leading-relaxed text-[#d7e6f5]">
                    {selectedEntry.hold_reason || selectedEntry.key_warning_or_blocker || 'This entry is ready to distribute.'}
                  </p>
                  <p className="mt-2 text-xs text-[#7b93ad]">
                    {selectedEntry.can_revisit_later ? 'Can be revisited later.' : 'Not currently expected to re-enter the queue automatically.'}
                  </p>
                  {selectedEntry.prior_selected_title_variant ? (
                    <p className="mt-2 text-xs text-[#7b93ad]">Prior selected title: {selectedEntry.prior_selected_title_variant}</p>
                  ) : null}
                </div>

                <PenaltyPanel penalties={selectedEntry.distribution_penalties} />
                <SupportPanel support={findCandidateSupport(manifest.candidate_distribution_support, selectedEntry.candidate_key)} />

                <MetadataVariantsPanel
                  variants={selectedVariants}
                  selectedTitle={selectedEntry.selected_title_variant}
                  selectedDescription={selectedEntry.selected_description_variant}
                  selectedTags={selectedEntry.selected_tag_variant}
                />
              </div>
            ) : null}

            <DistributionHistoryPanel entries={selectedHistory.length ? selectedHistory : historyEntries} />
          </div>
        </div>
      )}
    </div>
  );
}

function Section({
  title,
  description,
  entries,
  selectedEntryId,
  onSelect,
  emphasis,
}: {
  title: string;
  description: string;
  entries: DistributionEntry[];
  selectedEntryId: string | null;
  onSelect: (entryId: string) => void;
  emphasis?: 'top' | 'standard' | 'held' | 'history';
}) {
  return (
    <div className="space-y-3">
      <div>
        <h3 className="section-title">{title}</h3>
        <p className="mt-1 text-sm text-[#7b93ad]">{description}</p>
      </div>
      {entries.length === 0 ? (
        <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-4 py-5 text-sm text-[#5a5a72]">
          Nothing in this section right now.
        </div>
      ) : (
        entries.map((entry) => (
          <DistributionEntryCard
            key={entry.distribution_entry_id}
            entry={entry}
            selected={selectedEntryId === entry.distribution_entry_id}
            onSelect={() => onSelect(entry.distribution_entry_id)}
            emphasis={emphasis}
          />
        ))
      )}
    </div>
  );
}

function SummaryStat({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-4 py-3">
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">{label}</div>
      <div className={`mt-2 text-2xl font-semibold ${tone}`}>{value}</div>
    </div>
  );
}

function InspectorMetric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-3">
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">{label}</div>
      <div className="mt-2 text-sm font-semibold text-white">{value}</div>
    </div>
  );
}

function PenaltyPanel({ penalties }: { penalties?: Record<string, number> }) {
  if (!penalties || Object.keys(penalties).length === 0) {
    return null;
  }

  return (
    <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-4">
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">Penalty context</div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {Object.entries(penalties).map(([key, value]) => (
          <InspectorMetric key={key} label={key.replaceAll('_', ' ')} value={`${(value * 100).toFixed(0)}%`} />
        ))}
      </div>
    </div>
  );
}

function SupportPanel({ support }: { support?: CandidateDistributionSupport | null }) {
  if (!support) {
    return null;
  }

  return (
    <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-4">
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">Candidate support summary</div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <InspectorMetric label="Attempt count" value={String(support.distribution_attempt_count)} />
        <InspectorMetric label="Freshness score" value={`${(support.distribution_freshness_score * 100).toFixed(0)}%`} />
        <InspectorMetric label="Repeat risk" value={`${(support.distribution_repeat_risk_score * 100).toFixed(0)}%`} />
        <InspectorMetric label="Variant quality" value={`${(support.distribution_variant_quality_score * 100).toFixed(0)}%`} />
      </div>
      <p className="mt-3 text-sm text-[#bfd2e7]">{support.distribution_rationale}</p>
    </div>
  );
}

function augmentEntryWithHistory(entry: DistributionEntry, history: DistributionHistoryEntry[]): DistributionEntry {
  const priorDistributionCount = history.filter(
    (item) => item.distribution_status === 'already_distributed' || Boolean(item.executed_time),
  ).length;
  const priorSelectedTitleVariant =
    history.find((item) => item.selected_title_variant && item.selected_title_variant !== entry.selected_title_variant)
      ?.selected_title_variant || history[0]?.selected_title_variant;
  const keyWarningOrBlocker = entry.key_warning_or_blocker || history[0]?.blockers?.[0] || history[0]?.warnings?.[0] || '';

  return {
    ...entry,
    prior_distribution_count: priorDistributionCount,
    prior_selected_title_variant: priorSelectedTitleVariant,
    key_warning_or_blocker: keyWarningOrBlocker,
  };
}

function findCandidateSupport(
  supportEntries: CandidateDistributionSupport[] | undefined,
  candidateKey: string,
): CandidateDistributionSupport | null {
  return supportEntries?.find((item) => item.candidate_key === candidateKey) || null;
}
