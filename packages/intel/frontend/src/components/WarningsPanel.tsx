'use client';

import { AlertCircle, AlertTriangle, Ban, EyeOff, Info } from 'lucide-react';

interface WarningsPanelProps {
  warnings: string[];
  blockers: string[];
  suppressedReasons?: string[];
  renderIssues?: string[];
  showEmptyState?: boolean;
  emptyStateMessage?: string;
}

export default function WarningsPanel({
  warnings,
  blockers,
  suppressedReasons,
  renderIssues,
  showEmptyState = true,
  emptyStateMessage = 'No warnings or blockers - all clean!',
}: WarningsPanelProps) {
  const hasIssues =
    warnings.length > 0 ||
    blockers.length > 0 ||
    Boolean(suppressedReasons && suppressedReasons.length > 0) ||
    Boolean(renderIssues && renderIssues.length > 0);

  if (!hasIssues) {
    if (!showEmptyState) {
      return (
        <div className="glass-card p-4 text-sm text-[#7b93ad]">
          No active warnings, blockers, or suppressed items are being surfaced for this state.
        </div>
      );
    }

    return (
      <div className="glass-card p-4 flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg bg-emerald-500/10 flex items-center justify-center shrink-0">
          <Info className="w-4 h-4 text-emerald-400" />
        </div>
        <span className="text-sm text-emerald-400 font-medium">{emptyStateMessage}</span>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {blockers.length > 0 && (
        <div className="glass-card p-4 border-red-500/10">
          <h4 className="text-[11px] font-bold uppercase tracking-[0.15em] text-red-400 mb-3 flex items-center gap-2">
            <div className="w-6 h-6 rounded-md bg-red-500/10 flex items-center justify-center">
              <Ban className="w-3.5 h-3.5" />
            </div>
            Blockers ({blockers.length})
          </h4>
          <ul className="space-y-2">
            {blockers.map((blocker, index) => (
              <li key={index} className="text-xs text-red-300/80 flex items-start gap-2 leading-relaxed">
                <span className="mt-1 w-1.5 h-1.5 rounded-full bg-red-500 shrink-0" />
                <span>{blocker}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {warnings.length > 0 && (
        <div className="glass-card p-4 border-amber-500/10">
          <h4 className="text-[11px] font-bold uppercase tracking-[0.15em] text-amber-400 mb-3 flex items-center gap-2">
            <div className="w-6 h-6 rounded-md bg-amber-500/10 flex items-center justify-center">
              <AlertTriangle className="w-3.5 h-3.5" />
            </div>
            Warnings ({warnings.length})
          </h4>
          <ul className="space-y-2">
            {warnings.map((warning, index) => (
              <li key={index} className="text-xs text-amber-300/80 flex items-start gap-2 leading-relaxed">
                <span className="mt-1 w-1.5 h-1.5 rounded-full bg-amber-500 shrink-0" />
                <span>{warning}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {renderIssues && renderIssues.length > 0 && (
        <div className="glass-card p-4 border-orange-500/10">
          <h4 className="text-[11px] font-bold uppercase tracking-[0.15em] text-orange-400 mb-3 flex items-center gap-2">
            <div className="w-6 h-6 rounded-md bg-orange-500/10 flex items-center justify-center">
              <AlertCircle className="w-3.5 h-3.5" />
            </div>
            Render Issues ({renderIssues.length})
          </h4>
          <ul className="space-y-2">
            {renderIssues.map((issue, index) => (
              <li key={index} className="text-xs text-orange-300/80 flex items-start gap-2 leading-relaxed">
                <span className="mt-1 w-1.5 h-1.5 rounded-full bg-orange-500 shrink-0" />
                <span>{issue}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {suppressedReasons && suppressedReasons.length > 0 && (
        <div className="glass-card p-4 border-[#ffffff]/[0.06]">
          <h4 className="text-[11px] font-bold uppercase tracking-[0.15em] text-[#5a5a72] mb-3 flex items-center gap-2">
            <div className="w-6 h-6 rounded-md bg-[#ffffff]/[0.04] flex items-center justify-center">
              <EyeOff className="w-3.5 h-3.5" />
            </div>
            Suppressed ({suppressedReasons.length})
          </h4>
          <ul className="space-y-2">
            {suppressedReasons.map((reason, index) => (
              <li key={index} className="text-xs text-[#5a5a72] flex items-start gap-2 leading-relaxed">
                <span className="mt-1 w-1.5 h-1.5 rounded-full bg-[#3a3a4e] shrink-0" />
                <span>{reason}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
