"use client";

/**
 * PipelineErrorCard — shows which stage failed with an error message and
 * a retry action. Used inside the ProcessingTimeline when a job has failed.
 */
import { AlertTriangle, RefreshCw } from "lucide-react";
import { Surface } from "@/design-system/Surface";
import { Button } from "@/design-system/Button";
import type { PipelineStage } from "@/lib/api";
import { useState } from "react";
import { useApi } from "@/lib/api/runtime";

interface PipelineErrorCardProps {
  /** The job ID for retry navigation. */
  jobId: string;
  /** The pipeline stage that failed, if known. */
  failedStage?: PipelineStage | null;
  /** Human-readable error message from the job. */
  errorMessage?: string | null;
}

export function PipelineErrorCard({ jobId, failedStage, errorMessage }: PipelineErrorCardProps) {
  const { endpoints } = useApi();
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<string | null>(null);
  const onRetry = async () => {
    if (!endpoints) {
      setRetryError("Processing API is unavailable. Please try again later.");
      return;
    }
    setRetrying(true);
    setRetryError(null);
    try {
      await endpoints.retryJob(jobId);
      window.location.href = `/app/processing?job_id=${encodeURIComponent(jobId)}`;
    } catch (error) {
      setRetryError(error instanceof Error ? error.message : "Could not retry processing.");
      setRetrying(false);
    }
  };
  return (
    <Surface variant="card" className="border-[color:var(--color-status-failed)]/30">
      <div className="flex items-start gap-4">
        <div className="h-10 w-10 rounded-xl bg-[color:var(--color-status-failed)]/10 border border-[color:var(--color-status-failed)]/20 flex items-center justify-center shrink-0">
          <AlertTriangle className="h-5 w-5 text-[color:var(--color-status-failed)]" strokeWidth={2} />
        </div>
        <div className="flex-1 min-w-0 space-y-1">
          <h3 className="text-sm font-semibold text-[color:var(--color-status-failed)]">
            Pipeline failed
          </h3>
          {failedStage && (
            <p className="text-xs text-[color:var(--color-text-secondary)]">
              Failed at stage: <span className="font-mono text-[color:var(--color-text-primary)]">{failedStage.label}</span>
            </p>
          )}
          {errorMessage && (
            <p className="text-xs text-[color:var(--color-text-tertiary)] font-mono mt-1 p-2 rounded-md bg-[color:var(--color-surface-2)] border border-[color:var(--color-border-soft)]">
              {errorMessage}
            </p>
          )}
          {retryError && <p role="alert" className="text-xs text-[color:var(--color-status-failed)]">{retryError}</p>}
          <div className="flex items-center gap-2 mt-3">
            <Button variant="primary" size="sm" onClick={() => void onRetry()} disabled={retrying}>
              <RefreshCw className="h-3.5 w-3.5" />
              {retrying ? "Retrying..." : "Retry pipeline"}
            </Button>
            <a href="/app/upload">
              <Button variant="ghost" size="sm">
                Upload a new match
              </Button>
            </a>
          </div>
        </div>
      </div>
    </Surface>
  );
}
