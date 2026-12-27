'use client';

import { PLATFORM_TARGET_LABELS, type DistributionHistoryEntry } from '@/lib/types';

interface DistributionHistoryPanelProps {
  entries: DistributionHistoryEntry[];
}

function humanize(value: string) {
  return value.replaceAll('_', ' ');
}

export default function DistributionHistoryPanel({ entries }: DistributionHistoryPanelProps) {
  return (
    <div className="glass-card p-5 space-y-4">
      <div>
        <div className="section-kicker">Distribution History</div>
        <h3 className="mt-2 text-lg font-semibold text-white">Recent distribution activity</h3>
        <p className="mt-1 text-sm text-[#7b93ad]">
          Lightweight visibility into recent scheduled and executed distribution states.
        </p>
      </div>

      {entries.length === 0 ? (
        <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-4 py-8 text-center text-sm text-[#7b93ad]">
          No distribution history yet.
        </div>
      ) : (
        <div className="space-y-3">
          {entries.slice(0, 8).map((entry) => (
            <div
              key={`${entry.distribution_entry_id}-${entry.platform_target}-${entry.executed_time || entry.scheduled_time || 'pending'}`}
              className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-4 py-3"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="badge badge--accent">{PLATFORM_TARGET_LABELS[entry.platform_target]}</span>
                    <span className="status-chip status-chip--muted">{humanize(entry.distribution_status)}</span>
                    {entry.publish_upload_status ? (
                      <span className="badge">{entry.publish_upload_status}</span>
                    ) : null}
                  </div>
                  <div className="mt-2 text-sm font-semibold text-white">
                    {entry.selected_title_variant || entry.candidate_key}
                  </div>
                  <div className="mt-1 text-xs text-[#7b93ad]">{entry.candidate_key}</div>
                </div>
                <div className="text-right text-xs text-[#7b93ad]">
                  <div>Executed: {entry.executed_time || 'Not executed yet'}</div>
                  <div className="mt-1">Scheduled: {entry.scheduled_time || 'No scheduled slot'}</div>
                </div>
              </div>

              {entry.history_reason ? (
                <p className="mt-3 text-xs leading-relaxed text-[#a8bdd4]">{entry.history_reason}</p>
              ) : null}

              {entry.warnings?.length ? (
                <div className="mt-3 rounded-xl border border-amber-400/20 bg-amber-400/10 px-3 py-2 text-xs text-amber-200">
                  Warnings: {entry.warnings.join(' • ')}
                </div>
              ) : null}

              {entry.blockers?.length ? (
                <div className="mt-3 rounded-xl border border-red-400/20 bg-red-400/10 px-3 py-2 text-xs text-red-200">
                  Failures / blockers: {entry.blockers.join(' • ')}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
