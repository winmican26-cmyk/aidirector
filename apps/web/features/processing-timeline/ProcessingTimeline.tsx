"use client";

import { useState } from "react";
import { Surface } from "@/design-system/Surface";
import { Badge } from "@/design-system/Badge";
import { PipelineStageNode } from "@/components/pipeline/PipelineStageNode";
import { PipelineErrorCard } from "@/components/error-handling/PipelineErrorCard";
import { useJobView } from "@/hooks/useJobView";
import { currentStage } from "@/services/pipeline-stages";
import { useApi } from "@/lib/api/runtime";
import { formatRelativeTime, shortenHash, shortenId } from "@/lib/format";

interface Props {
  jobId: string;
}

export function ProcessingTimeline({ jobId }: Props) {
  const { endpoints } = useApi();
  const { view, stages, loading } = useJobView(jobId);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<string | null>(null);
  const [retryDone, setRetryDone] = useState(false);

  if (loading || !view) {
    return (
      <Surface variant="card" className="text-center py-12 text-sm text-[color:var(--color-text-tertiary)]">
        Loading pipeline…
      </Surface>
    );
  }

  const active = currentStage(stages);
  const totalElapsed = stages.reduce((acc, s) => acc + (s.elapsed_seconds ?? 0), 0);
  const failedStage = stages.find((s) => s.status === "failed");
  const missingExports = view.job.status === "succeeded" && view.exports.length === 0;

  async function onRetry() {
    if (!endpoints) {
      setRetryError("API not ready yet — try again in a moment.");
      return;
    }
    setRetrying(true);
    setRetryError(null);
    try {
      await endpoints.retryJob(jobId);
      setRetryDone(true);
    } catch (e) {
      setRetryError(e instanceof Error ? e.message : "Retry failed");
    } finally {
      setRetrying(false);
    }
  }

  if (view.job.status === "failed") {
    return (
      <div className="space-y-4">
        <PipelineErrorCard jobId={jobId} failedStage={failedStage} errorMessage={view.job.error} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <Surface variant="elevated">
        <div className="flex items-start justify-between gap-6 flex-wrap">
          <div>
            <h2 className="text-xl font-semibold tracking-tight text-[color:var(--color-text-primary)]">
              {view.upload.filename}
            </h2>
            <p className="text-xs text-[color:var(--color-text-tertiary)] mt-1 font-mono uppercase tracking-wide">
              job {shortenId(view.job.id)} · intel {shortenHash(view.job.intel_submodule_sha)} · created{" "}
              {formatRelativeTime(view.job.created_at)}
            </p>
          </div>
          <div className="flex flex-col items-end gap-2">
            <Badge
              status={
                view.job.status === "succeeded"
                  ? "succeeded"
                  : view.job.status === "running"
                    ? "running"
                    : "queued"
              }
              pulse={view.job.status === "running"}
            >
              {view.job.status}
            </Badge>
            <span className="font-mono text-[10px] uppercase tracking-wider text-[color:var(--color-text-tertiary)]">
              active stage: {active.label}
            </span>
          </div>
        </div>
        <div className="mt-6 grid grid-cols-2 md:grid-cols-5 gap-3">
          <Metric label="Scenes" value={view.scenes.length} />
          <Metric label="Candidates" value={view.candidates.length} />
          <Metric
            label="Variants"
            value={
              view.director_plan
                ? view.director_plan.selected_candidates.reduce((a, c) => a + (c.variants?.length ?? 0), 0)
                : 0
            }
          />
          <Metric label="Exports" value={view.exports.length} />
          <Metric label="Cost" value={`$${(view.job.cost_actual_cents / 100).toFixed(2)}`} mono />
        </div>
        {missingExports && (
          <div className="mt-6 flex items-center gap-4 flex-wrap">
            <p className="text-sm text-[color:var(--color-text-secondary)]">
              This job finished without rendered exports. Retry to regenerate clips and the match summary.
            </p>
            <button
              type="button"
              onClick={onRetry}
              disabled={retrying || retryDone}
              className="px-4 py-2 rounded-lg bg-white text-black text-sm font-semibold disabled:opacity-50"
            >
              {retryDone ? "Retry queued" : retrying ? "Retrying…" : "Retry render exports"}
            </button>
            {retryError && <p className="text-sm text-red-400">{retryError}</p>}
          </div>
        )}
      </Surface>
      <Surface variant="card">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-sm font-semibold uppercase tracking-[0.18em] text-[color:var(--color-text-secondary)]">
            Processing timeline
          </h3>
          <span className="font-mono text-[11px] text-[color:var(--color-text-tertiary)] tabular-nums">
            {totalElapsed > 0 ? `${totalElapsed.toFixed(1)}s total` : "—"}
          </span>
        </div>
        <div className="space-y-0">
          {stages.map((stage, i) => (
            <PipelineStageNode key={stage.key} stage={stage} index={i} isLast={i === stages.length - 1} />
          ))}
        </div>
      </Surface>
    </div>
  );
}

function Metric({ label, value, mono }: { label: string; value: number | string; mono?: boolean }) {
  return (
    <div className="rounded-lg border border-[color:var(--color-border)] p-3 bg-[color:var(--color-surface)]">
      <div className="text-[10px] uppercase tracking-[0.18em] text-[color:var(--color-text-tertiary)]">{label}</div>
      <div className={`mt-0.5 text-xl ${mono ? "font-mono" : "font-semibold"} tabular-nums text-[color:var(--color-text-primary)]`}>
        {value}
      </div>
    </div>
  );
}
