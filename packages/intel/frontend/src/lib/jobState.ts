import type { Job, JobStatus, ProductSafeTruthState } from './types';

export interface JobStatusBanner {
  title: string;
  detail: string;
  tone: 'info' | 'success' | 'warning' | 'error';
}

const STAGE_LABELS: Record<string, string> = {
  not_started: 'Not started',
  upload: 'Upload',
  candidate: 'Candidate stage',
  analysis: 'Analysis',
  review: 'Review stage',
  football_intelligence: 'Football Intelligence',
  render: 'Render stage',
  publishing: 'Publishing stage',
  distribution: 'Distribution stage',
  export_ready: 'Export ready',
  finished: 'Finished',
  failed: 'Failed',
};

export function normalizeJobStatus(status?: string | null, durableStatus?: string | null): JobStatus {
  const resolved = String(durableStatus || status || 'queued');
  if (resolved === 'running' || resolved === 'processing') return 'running';
  if (resolved === 'recoverable_interrupted') return 'recoverable_interrupted';
  if (resolved === 'failed' || resolved === 'blocked' || resolved === 'cancelled') return 'failed';
  if (resolved === 'completed' || resolved === 'completed_with_warnings' || resolved === 'complete') return 'complete';
  if (resolved === 'uploading') return 'uploading';
  return 'queued';
}

export function humanizeStage(stage?: string | null): string {
  const normalized = String(stage || 'not_started');
  return STAGE_LABELS[normalized] || normalized.replaceAll('_', ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

export function formatTruthStateLabel(state?: ProductSafeTruthState | string | null): string {
  switch (state) {
    case 'fully_real':
      return 'Fully Real';
    case 'degraded_but_honest':
    case 'reconstructed_partial_state':
      return 'Partial';
    case 'synthetic_demo_only':
      return 'Synthetic';
    case 'not_safe_for_claims':
    default:
      return 'Unknown';
  }
}

export function getJobStatusBanner(job: Job): JobStatusBanner {
  const stageLabel = humanizeStage(job.pipeline_stage);
  const progress = clampPercent(job.progress_percent);

  if (job.status === 'running') {
    return {
      title: `Processing: ${stageLabel}${progress > 0 ? ` (${progress}%)` : ''}`,
      detail: 'The durable job runner is actively processing this job.',
      tone: 'info',
    };
  }

  if (job.status === 'failed') {
    return {
      title: `Job failed: ${job.last_error_message || 'Unknown failure'}`,
      detail: job.last_error_code ? `Error code: ${job.last_error_code}` : 'The job ended in a failed state.',
      tone: 'error',
    };
  }

  if (job.status === 'recoverable_interrupted') {
    return {
      title: 'Processing interrupted. Retry available.',
      detail: job.last_error_message || 'The backend restarted while this job was running.',
      tone: 'warning',
    };
  }

  if (job.status === 'complete') {
    return {
      title: 'Completed successfully',
      detail: `${job.ready_clips} clip${job.ready_clips === 1 ? '' : 's'} ready for review/export.`,
      tone: 'success',
    };
  }

  if (job.status === 'queued' || job.status === 'uploading') {
    return {
      title: 'Queued for processing',
      detail: 'The durable runner has accepted the job and will start shortly.',
      tone: 'info',
    };
  }

  return {
    title: 'Job status unavailable',
    detail: 'The product could not classify the current job state.',
    tone: 'warning',
  };
}

export function shouldShowCleanState(job: Job, hasIssues: boolean): boolean {
  return job.status === 'complete' && !hasIssues;
}

export function clampPercent(value?: number | null): number {
  const numeric = Number(value || 0);
  if (!Number.isFinite(numeric)) return 0;
  return Math.max(0, Math.min(100, Math.round(numeric)));
}
