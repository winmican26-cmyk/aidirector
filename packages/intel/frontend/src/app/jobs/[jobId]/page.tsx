'use client';

import type { ReactNode } from 'react';
import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, ArrowLeft, Ban, CheckCircle2, Download, EyeOff, Film, Loader2, RotateCcw } from 'lucide-react';
import Link from 'next/link';
import { useParams } from 'next/navigation';

import PipelineStatusPanel from '@/components/PipelineStatusPanel';
import WarningsPanel from '@/components/WarningsPanel';
import { getJobStatusBanner, humanizeStage, shouldShowCleanState, clampPercent, formatTruthStateLabel } from '@/lib/jobState';
import { mapBackendJob } from '@/lib/mappers';
import type { Job, PipelineStatus } from '@/lib/types';

const API_BASE = '';

const PIPELINE_STAGES: PipelineStatus[] = [
  { stage: 'upload', status: 'pending', label: 'Upload', progress: 0 },
  { stage: 'analysis', status: 'pending', label: 'Analysis', progress: 0 },
  { stage: 'football_intelligence', status: 'pending', label: 'Football Intelligence (FI-1-FI-13)', progress: 0 },
  { stage: 'render', status: 'pending', label: 'Render (RG-1-RG-8)', progress: 0 },
  { stage: 'export_ready', status: 'pending', label: 'Export Ready', progress: 0 },
];

export default function JobDetailPage() {
  const params = useParams();
  const jobId = params.jobId as string;
  const [job, setJob] = useState<Job | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [retryFeedback, setRetryFeedback] = useState<string | null>(null);

  const fetchJob = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/jobs/${jobId}`);
      if (!res.ok) throw new Error('Job not found');
      const data = await res.json();
      setJob(mapBackendJob(data as Record<string, unknown>));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load job');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchJob();
  }, [jobId]);

  useEffect(() => {
    if (!job) return;
    if (!['running', 'queued', 'uploading'].includes(job.status)) return;

    const interval = setInterval(() => {
      void fetchJob();
    }, 4000);

    return () => clearInterval(interval);
  }, [job]);

  const handleRetry = async () => {
    if (!job || !job.retryable || retrying) return;
    setRetrying(true);
    setRetryFeedback(null);
    try {
      const response = await fetch(`${API_BASE}/api/jobs/${jobId}/retry`, { method: 'POST' });
      const payload = await response.json();
      if (!response.ok) {
        const detail = typeof payload?.detail === 'string' ? payload.detail : 'Retry failed.';
        throw new Error(detail);
      }
      setRetryFeedback('Retry queued. Waiting for the durable runner to restart the job.');
      await fetchJob();
    } catch (err) {
      setRetryFeedback(err instanceof Error ? err.message : 'Retry failed.');
    } finally {
      setRetrying(false);
    }
  };

  const pipelineStages = useMemo(() => buildPipelineStages(job), [job]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-8 h-8 text-indigo-400 animate-spin" />
      </div>
    );
  }

  if (error || !job) {
    return (
      <div className="empty-state">
        <div className="empty-state__icon">!</div>
        <h3 className="empty-state__title">Job not found</h3>
        <p className="empty-state__desc">{error || 'The requested job does not exist.'}</p>
        <Link href="/" className="btn--primary btn mt-6">Back to Dashboard</Link>
      </div>
    );
  }

  const banner = getJobStatusBanner(job);
  const truthLabel = formatTruthStateLabel(job.product_safe_truth_state);
  const hasWarningsPanelIssues =
    (job.warnings?.length || 0) > 0 ||
    (job.blockers?.length || 0) > 0 ||
    job.suppressed_clips > 0 ||
    job.status === 'failed' ||
    job.status === 'recoverable_interrupted';
  const showCleanState = shouldShowCleanState(job, hasWarningsPanelIssues);
  const currentStageLabel = humanizeStage(job.pipeline_stage);

  return (
    <div className="space-y-8">
      <div className="flex items-start justify-between gap-4">
        <div>
          <Link href="/" className="text-xs text-[#5a5a72] hover:text-[#a0a0b8] flex items-center gap-1 mb-2 transition-colors">
            <ArrowLeft className="w-3 h-3" /> Back to Dashboard
          </Link>
          <h1 className="text-2xl font-bold text-[#f0f0f8] tracking-tight">{job.title}</h1>
          <p className="text-sm text-[#5a5a72] mt-1 font-mono text-xs">
            {(job.source_video || job.source_video_name || '').split('/').pop()} - Created {new Date(job.created_at).toLocaleString()}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 justify-end">
          {job.retryable ? (
            <button onClick={handleRetry} disabled={retrying} className="btn--secondary btn text-sm flex items-center gap-1.5">
              {retrying ? <Loader2 className="w-4 h-4 animate-spin" /> : <RotateCcw className="w-4 h-4" />}
              {retrying ? 'Retrying...' : 'Retry Job'}
            </button>
          ) : null}
          <Link href={`/jobs/${jobId}/review`} className="btn--primary btn text-sm">Review Clips</Link>
          <Link href={`/jobs/${jobId}/exports`} className="btn--secondary btn text-sm flex items-center gap-1.5">
            <Download className="w-4 h-4" /> Exports & Distribution
          </Link>
        </div>
      </div>

      <div className="divider" />

      <StatusBanner title={banner.title} detail={banner.detail} tone={banner.tone} />

      {retryFeedback ? (
        <div className="rounded-2xl border border-sky-400/20 bg-sky-400/10 px-4 py-3 text-sm text-sky-100">
          {retryFeedback}
        </div>
      ) : null}

      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <MetricCard icon={<Film className="metric-icon" />} value={job.total_clips} label="Total Clips" />
        <MetricCard icon={<CheckCircle2 className="metric-icon" style={{ color: 'var(--success)' }} />} value={job.ready_clips} label="Ready" tone="success" />
        <MetricCard icon={<AlertTriangle className="metric-icon" style={{ color: 'var(--warning)' }} />} value={job.warning_clips} label="Warnings" tone="warning" />
        <MetricCard icon={<Ban className="metric-icon" style={{ color: 'var(--error)' }} />} value={job.blocked_clips} label="Blocked" tone="error" />
        <MetricCard icon={<EyeOff className="metric-icon" />} value={job.suppressed_clips} label="Suppressed" />
      </div>

      <div className="glass-card p-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8]">Truth State</h2>
            <p className="mt-2 text-sm text-[#7b93ad]">
              Provenance is surfaced directly so operators can see whether this job stayed fully real, became partial, entered synthetic territory, or remains unknown.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <span className="badge">Truth: {truthLabel}</span>
            {job.product_safe_truth_state ? <span className="badge">State: {job.product_safe_truth_state.replaceAll('_', ' ')}</span> : null}
            {job.execution_mode ? <span className="badge">Mode: {job.execution_mode.replaceAll('_', ' ')}</span> : null}
            {job.user_visible_synthetic_present ? <span className="badge">Synthetic visible output present</span> : null}
          </div>
        </div>

        {job.truth_stage_summary && Object.keys(job.truth_stage_summary).length > 0 ? (
          <div className="mt-5 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {Object.entries(job.truth_stage_summary).map(([stage, source]) => (
              <div key={stage} className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-4 py-3">
                <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">{stage.replaceAll('_', ' ')}</div>
                <div className="mt-2 text-sm font-semibold text-white">{source.replaceAll('_', ' ')}</div>
              </div>
            ))}
          </div>
        ) : (
          <div className="mt-5 rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-4 py-4 text-sm text-[#7b93ad]">
            Truth stage summary is not available yet for this job.
          </div>
        )}
      </div>

      {job.status === 'failed' || job.status === 'recoverable_interrupted' ? (
        <div className="glass-card p-5 border border-red-500/10">
          <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-red-300">Failure Details</h2>
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <FailureMetric label="Error" value={job.last_error_code || 'unknown_error'} />
            <FailureMetric label="Reason" value={job.last_error_message || 'No human-readable message was provided.'} />
          </div>
        </div>
      ) : null}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="glass-card p-5">
          <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8] mb-4">Pipeline Status</h2>
          <p className="mb-4 text-sm text-[#8f8fa8]">Current stage, progress, and durable execution flow.</p>
          <PipelineStatusPanel
            stages={pipelineStages}
            isReadyForReview={job.status === 'complete'}
            warnings={job.warnings || []}
            currentStageLabel={currentStageLabel}
            progressPercent={['running', 'queued', 'uploading'].includes(job.status) ? clampPercent(job.progress_percent) : undefined}
          />
        </div>
        <div className="glass-card p-5">
          <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8] mb-4">Warnings & Issues</h2>
          <WarningsPanel
            warnings={job.warnings || []}
            blockers={job.blockers || []}
            suppressedReasons={
              job.suppressed_clips > 0 ? [`${job.suppressed_clips} clips suppressed - low-value content or no safe text region`] : []
            }
            renderIssues={
              job.status === 'failed' || job.status === 'recoverable_interrupted'
                ? [`${job.last_error_code || 'job_state_issue'}: ${job.last_error_message || 'Job is not currently healthy.'}`]
                : []
            }
            showEmptyState={showCleanState}
          />
        </div>
      </div>

      <div className="glass-card p-5">
        <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8] mb-4">Quick Actions</h2>
        <div className="flex flex-wrap gap-2">
          {job.retryable ? (
            <button onClick={handleRetry} disabled={retrying} className="btn--secondary btn">
              {retrying ? 'Retrying...' : 'Retry Job'}
            </button>
          ) : null}
          <Link href={`/jobs/${jobId}/review`} className="btn--primary btn">Review Generated Clips</Link>
          <Link href={`/jobs/${jobId}/exports`} className="btn--secondary btn">View Exports & Distribution Queue</Link>
        </div>
      </div>

      <div className="text-xs text-[#2a2a3e] italic leading-relaxed pt-4 border-t border-[#ffffff]/[0.04]">
        This is a workflow/product surface on top of the current engine. It provides a real operator-facing app without claiming full commercial platform completeness. Auth/billing/collaboration may be incomplete or absent.
      </div>
    </div>
  );
}

function buildPipelineStages(job: Job | null): PipelineStatus[] {
  if (!job) return PIPELINE_STAGES;

  if (job.status === 'complete') {
    return PIPELINE_STAGES.map((stage) => ({ ...stage, status: 'complete', progress: 100 }));
  }

  const mappedStage = mapBackendStageToPipelineStage(job.pipeline_stage);
  const currentIndex = PIPELINE_STAGES.findIndex((stage) => stage.stage === mappedStage);
  const currentFailed = job.status === 'failed' || job.status === 'recoverable_interrupted';

  return PIPELINE_STAGES.map((stage, index) => {
    if (currentIndex === -1) {
      return stage;
    }
    if (index < currentIndex) {
      return { ...stage, status: 'complete', progress: 100 };
    }
    if (index === currentIndex) {
      return {
        ...stage,
        status: currentFailed ? 'failed' : ['queued', 'uploading'].includes(job.status) ? 'pending' : 'running',
        progress: clampPercent(job.progress_percent),
      };
    }
    return { ...stage, status: 'pending', progress: 0 };
  });
}

function mapBackendStageToPipelineStage(stage: string): PipelineStatus['stage'] {
  switch (stage) {
    case 'upload':
      return 'upload';
    case 'candidate':
    case 'analysis':
      return 'analysis';
    case 'review':
    case 'football_intelligence':
      return 'football_intelligence';
    case 'render':
      return 'render';
    case 'publishing':
    case 'distribution':
    case 'export_ready':
    case 'finished':
      return 'export_ready';
    default:
      return 'upload';
  }
}

function StatusBanner({
  title,
  detail,
  tone,
}: {
  title: string;
  detail: string;
  tone: 'info' | 'success' | 'warning' | 'error';
}) {
  const toneStyles = {
    info: 'border-sky-400/20 bg-sky-400/10 text-sky-100',
    success: 'border-emerald-400/20 bg-emerald-400/10 text-emerald-100',
    warning: 'border-amber-400/20 bg-amber-400/10 text-amber-100',
    error: 'border-red-400/20 bg-red-400/10 text-red-100',
  };

  return (
    <div className={`rounded-2xl border px-4 py-4 ${toneStyles[tone]}`}>
      <div className="text-sm font-semibold">{title}</div>
      <div className="mt-1 text-sm opacity-90">{detail}</div>
    </div>
  );
}

function MetricCard({
  icon,
  value,
  label,
  tone,
}: {
  icon: ReactNode;
  value: number;
  label: string;
  tone?: 'success' | 'warning' | 'error';
}) {
  const valueClass =
    tone === 'success' ? 'metric-value--success' : tone === 'warning' ? 'metric-value--warning' : tone === 'error' ? 'metric-value--error' : 'metric-value';

  return (
    <div className="metric-card">
      {icon}
      <div className={valueClass}>{value}</div>
      <div className="metric-label">{label}</div>
    </div>
  );
}

function FailureMetric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-4">
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">{label}</div>
      <div className="mt-2 text-sm font-semibold text-white break-words">{value}</div>
    </div>
  );
}
