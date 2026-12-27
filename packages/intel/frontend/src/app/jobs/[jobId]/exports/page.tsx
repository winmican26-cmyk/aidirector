'use client';

import { useEffect, useState } from 'react';
import { ArrowLeft, Download, Film, Loader2, Scissors } from 'lucide-react';
import Link from 'next/link';
import { useParams } from 'next/navigation';

import ClipPreviewPlayer from '@/components/ClipPreviewPlayer';
import DistributionQueuePanel from '@/components/DistributionQueuePanel';
import ExportActions from '@/components/ExportActions';
import ExportManifestPanel from '@/components/ExportManifestPanel';
import PreviewStatePanel from '@/components/PreviewStatePanel';
import PreviewStrip from '@/components/PreviewStrip';
import WarningsPanel from '@/components/WarningsPanel';
import { formatTruthStateLabel } from '@/lib/jobState';
import {
  mapBackendJob,
  mapDistributionHistorySummary,
  mapDistributionManifest,
  mapExportManifestToClips,
  mapLongFormOutputsToClips,
  mapMetadataVariantsSummary,
} from '@/lib/mappers';
import type {
  ClipData,
  DistributionHistorySummary,
  DistributionManifest,
  ExportManifest,
  Job,
  MetadataVariantsSummary,
} from '@/lib/types';

type OutputTab = 'short_form' | 'long_form';

const API_BASE = '';

const EMPTY_DISTRIBUTION_MANIFEST: DistributionManifest = {
  distribution_manifest_version: '1.0',
  total_entries: 0,
  ready_for_distribution_count: 0,
  ready_for_distribution_with_warnings_count: 0,
  held_for_rotation_count: 0,
  held_for_quality_count: 0,
  already_distributed_count: 0,
  blocked_from_distribution_count: 0,
  top_distribution_candidates: [],
  distribution_entries: [],
  held_entries: [],
  summary_stats: {},
  blockers: [{ reason: 'distribution_plan_not_generated' }],
  honest_limits:
    'This is not a full calendar scheduler. This is not campaign analytics. This is not multi-user approval workflow. It exposes distribution planning and metadata variation clearly within the product UI. It improves operator control without claiming full marketing suite functionality.',
};

const EMPTY_VARIANTS: MetadataVariantsSummary = {
  metadata_variant_sets: [],
  summary_stats: {},
  blockers: [{ reason: 'metadata_variants_not_generated' }],
  honest_limits:
    'This is not a full calendar scheduler. This is not campaign analytics. This is not multi-user approval workflow. It exposes distribution planning and metadata variation clearly within the product UI. It improves operator control without claiming full marketing suite functionality.',
};

const EMPTY_HISTORY: DistributionHistorySummary = {
  distribution_history_entries: [],
  summary_stats: {},
  blockers: [{ reason: 'distribution_history_not_generated' }],
  honest_limits:
    'This is not a full calendar scheduler. This is not campaign analytics. This is not multi-user approval workflow. It exposes distribution planning and metadata variation clearly within the product UI. It improves operator control without claiming full marketing suite functionality.',
};

export default function ExportPage() {
  const params = useParams();
  const jobId = params.jobId as string;

  const [manifest, setManifest] = useState<ExportManifest | null>(null);
  const [distributionManifest, setDistributionManifest] = useState<DistributionManifest>(EMPTY_DISTRIBUTION_MANIFEST);
  const [metadataVariants, setMetadataVariants] = useState<MetadataVariantsSummary>(EMPTY_VARIANTS);
  const [distributionHistory, setDistributionHistory] = useState<DistributionHistorySummary>(EMPTY_HISTORY);
  const [selectedExportKey, setSelectedExportKey] = useState<string | null>(null);
  const [selectedLongFormKey, setSelectedLongFormKey] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<OutputTab>('short_form');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    setLoading(true);
    setError(null);
    const fetchWorkspace = async () => {
      try {
        const [manifestRes, distributionRes, variantsRes, historyRes, jobRes] = await Promise.allSettled([
          fetch(`${API_BASE}/api/jobs/${jobId}/export-manifest`),
          fetch(`${API_BASE}/api/jobs/${jobId}/distribution-plan`),
          fetch(`${API_BASE}/api/jobs/${jobId}/metadata-variants`),
          fetch(`${API_BASE}/api/jobs/${jobId}/distribution-history`),
          fetch(`${API_BASE}/api/jobs/${jobId}`),
        ]);

        if (manifestRes.status !== 'fulfilled' || !manifestRes.value.ok) {
          const statusCode = manifestRes.status === 'fulfilled' ? manifestRes.value.status : 0;
          throw new Error(statusCode === 404 ? 'Job not found' : 'Failed to load export manifest');
        }

        const manifestData = await manifestRes.value.json();
        setManifest(manifestData);
        const previewClips = mapExportManifestToClips(manifestData);
        setSelectedExportKey(previewClips[0]?.candidate_key || null);
        const longFormClips = mapLongFormOutputsToClips(manifestData);
        setSelectedLongFormKey(longFormClips[0]?.candidate_key || null);

        if (distributionRes.status === 'fulfilled' && distributionRes.value.ok) {
          setDistributionManifest(mapDistributionManifest(await distributionRes.value.json() as Record<string, unknown>));
        } else {
          setDistributionManifest(EMPTY_DISTRIBUTION_MANIFEST);
        }

        if (variantsRes.status === 'fulfilled' && variantsRes.value.ok) {
          setMetadataVariants(mapMetadataVariantsSummary(await variantsRes.value.json() as Record<string, unknown>));
        } else {
          setMetadataVariants(EMPTY_VARIANTS);
        }

        if (historyRes.status === 'fulfilled' && historyRes.value.ok) {
          setDistributionHistory(mapDistributionHistorySummary(await historyRes.value.json() as Record<string, unknown>));
        } else {
          setDistributionHistory(EMPTY_HISTORY);
        }

        if (jobRes.status === 'fulfilled' && jobRes.value.ok) {
          setJob(mapBackendJob(await jobRes.value.json() as Record<string, unknown>));
        }

        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load export workspace');
      } finally {
        setLoading(false);
      }
    };

    fetchWorkspace();
  }, [jobId, retryCount]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-8 h-8 text-indigo-400 animate-spin" />
      </div>
    );
  }

  if (error || !manifest) {
    return (
      <div className="empty-state">
        <div className="empty-state__icon">!</div>
        <h3 className="empty-state__title">Failed to load exports</h3>
        <p className="empty-state__desc">{error || 'The export workspace could not be loaded.'}</p>
        <div className="flex gap-3 mt-6">
          <button onClick={() => setRetryCount(c => c + 1)} className="btn--primary btn">Try Again</button>
          <Link href={`/jobs/${jobId}`} className="btn--secondary btn">Back to Job</Link>
        </div>
      </div>
    );
  }

  const distributionWarnings = [
    ...(distributionManifest.blockers || []).map((item) => normalizeDistributionNotice(item.reason)),
    ...(metadataVariants.blockers || []).map((item) => normalizeDistributionNotice(item.reason)),
    ...(distributionHistory.blockers || []).map((item) => normalizeDistributionNotice(item.reason)),
  ];
  const exportPreviewClips: ClipData[] = mapExportManifestToClips(manifest).filter((c) => !c.is_long_form);
  const longFormClips: ClipData[] = mapLongFormOutputsToClips(manifest);
  const selectedExportClip = exportPreviewClips.find((clip) => clip.candidate_key === selectedExportKey) || exportPreviewClips[0] || null;
  const selectedLongFormClip = longFormClips.find((c) => c.candidate_key === selectedLongFormKey) || longFormClips[0] || null;
  const downloadEnabled = job?.plan?.toUpperCase() !== 'FREE';
  const longFormUrl = selectedLongFormClip?.export_url || selectedLongFormClip?.download_url || null;

  return (
    <div className="space-y-8">
      <div>
        <Link href={`/jobs/${jobId}`} className="text-xs text-[#5a5a72] hover:text-[#a0a0b8] flex items-center gap-1 mb-2 transition-colors">
          <ArrowLeft className="w-3 h-3" /> Back to Job
        </Link>
        <h1 className="text-2xl font-bold text-[#f0f0f8] tracking-tight">Export & Distribution Workspace</h1>
        <p className="text-sm text-[#5a5a72] mt-1">
          Review generated clips, inspect the next-post queue, and understand what is being held, rotated, or already distributed.
        </p>
        <div className="mt-3 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap gap-2">
            {job ? <span className="badge">Truth: {formatTruthStateLabel(job.product_safe_truth_state)}</span> : null}
            {job?.product_safe_truth_state ? <span className="badge">{job.product_safe_truth_state.replaceAll('_', ' ')}</span> : null}
            {manifest.truth_source ? <span className="badge">Preview truth source: {manifest.truth_source.replaceAll('_', ' ')}</span> : null}
            {manifest.truth_fallback_reason ? <span className="badge">{manifest.truth_fallback_reason}</span> : null}
          </div>
          <ExportActions
            jobId={jobId}
            exportAllUrl={(manifest as any).bulk_download_url || null}
            longFormUrl={longFormUrl}
            downloadEnabled={downloadEnabled}
          />
        </div>
      </div>

      {job?.plan?.toUpperCase() === 'FREE' && (
        <div className="rounded-2xl border border-indigo-400/20 bg-indigo-400/10 px-5 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-500/20 text-indigo-400">
              <Download className="h-5 w-5" />
            </div>
            <div>
              <h4 className="text-sm font-bold text-white">Free Plan Restriction</h4>
              <p className="mt-1 text-xs text-[#a0a0b8]">
                Exporting and bulk downloads are only available on <b>Pro</b> or <b>Enterprise</b> plans.
                Upgrade now to unlock high-resolution exports without watermarks.
              </p>
            </div>
            <Link href="/pricing" className="ml-auto btn btn--primary btn-sm whitespace-nowrap">
              Upgrade Now
            </Link>
          </div>
        </div>
      )}

      {/* Output type tab switcher */}
      <div className="flex gap-1 rounded-xl border border-indigo-500/30 bg-[#13132a] p-1.5 w-fit shadow-lg">
        <button
          onClick={() => setActiveTab('short_form')}
          className={`flex items-center gap-2 rounded-lg px-5 py-2.5 text-sm font-semibold transition-all ${
            activeTab === 'short_form'
              ? 'bg-indigo-600 text-white shadow-md'
              : 'text-[#8888aa] hover:text-white hover:bg-white/[0.07]'
          }`}
        >
          <Scissors className="w-3.5 h-3.5" />
          Short-Form Clips
          {exportPreviewClips.length > 0 && (
            <span className={`ml-1 rounded-full px-2 py-0.5 text-xs font-bold ${activeTab === 'short_form' ? 'bg-white/25 text-white' : 'bg-indigo-500/20 text-indigo-300'}`}>
              {exportPreviewClips.length}
            </span>
          )}
        </button>
        <button
          onClick={() => setActiveTab('long_form')}
          className={`flex items-center gap-2 rounded-lg px-5 py-2.5 text-sm font-semibold transition-all ${
            activeTab === 'long_form'
              ? 'bg-indigo-600 text-white shadow-md'
              : 'text-[#8888aa] hover:text-white hover:bg-white/[0.07]'
          }`}
        >
          <Film className="w-3.5 h-3.5" />
          Long-Form Video
          {longFormClips.length > 0 && (
            <span className={`ml-1 rounded-full px-2 py-0.5 text-xs font-bold ${activeTab === 'long_form' ? 'bg-white/25 text-white' : 'bg-indigo-500/20 text-indigo-300'}`}>
              {longFormClips.length}
            </span>
          )}
        </button>
      </div>

      <div className="divider" />

      {/* ── Short-Form Tab ─────────────────────────────────────── */}
      {activeTab === 'short_form' && (
        <>
          {selectedExportClip ? (
            <div className="grid gap-6 xl:grid-cols-[1.05fr_0.95fr]">
              <div className="space-y-6">
                <ClipPreviewPlayer clip={selectedExportClip} autoplay={false} loop mutedByDefault />
                <PreviewStrip
                  clips={exportPreviewClips.slice(0, 8)}
                  selectedKey={selectedExportClip.candidate_key}
                  onSelect={setSelectedExportKey}
                  title="Top export candidates"
                />
              </div>
              <div className="space-y-6">
                <PreviewStatePanel clip={selectedExportClip} />
                {selectedExportClip.render_state === 'render_degraded' ? (
                  <div className="rounded-2xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-sm text-amber-100">
                    Degraded render status must be obvious before download or publish.
                  </div>
                ) : null}
              </div>
            </div>
          ) : (
            <div className="empty-state">
              <div className="empty-state__icon">
                <Scissors className="w-6 h-6" />
              </div>
              <h3 className="empty-state__title">No short-form clips</h3>
              <p className="empty-state__desc">No short-form clips were generated for this job.</p>
            </div>
          )}

          <DistributionQueuePanel
            manifest={distributionManifest}
            metadataVariants={metadataVariants.metadata_variant_sets}
            historyEntries={distributionHistory.distribution_history_entries}
          />

          <ExportManifestPanel manifest={manifest} downloadEnabled={downloadEnabled} jobId={jobId} />

          <WarningsPanel
            warnings={[
              ...(manifest.failed_outputs || []).length > 0 ? ['Some clips failed to render. Review failed outputs below.'] : [],
              ...distributionWarnings.filter((warning) => !warning.includes('not been generated yet')),
            ]}
            blockers={distributionWarnings.filter((warning) => warning.includes('not been generated yet'))}
            showEmptyState={(manifest.failed_outputs || []).length === 0 && distributionWarnings.length === 0}
          />
        </>
      )}

      {/* ── Long-Form Tab ──────────────────────────────────────── */}
      {activeTab === 'long_form' && (
        <>
          {selectedLongFormClip ? (
            <div className="grid gap-6 xl:grid-cols-[1.05fr_0.95fr]">
              <div className="space-y-6">
                <ClipPreviewPlayer clip={selectedLongFormClip} autoplay={false} loop={false} mutedByDefault />
                {longFormClips.length > 1 && (
                  <PreviewStrip
                    clips={longFormClips}
                    selectedKey={selectedLongFormClip.candidate_key}
                    onSelect={setSelectedLongFormKey}
                    title="Long-form outputs"
                  />
                )}
              </div>
              <div className="space-y-6">
                <PreviewStatePanel clip={selectedLongFormClip} />
                {downloadEnabled && longFormUrl ? (
                  <a
                    href={longFormUrl}
                    download
                    className="btn btn--primary flex items-center gap-2 w-full justify-center"
                  >
                    <Download className="w-4 h-4" /> Download Long-Form Video
                  </a>
                ) : !downloadEnabled ? (
                  <div className="rounded-2xl border border-indigo-400/20 bg-indigo-400/10 px-4 py-3 text-sm text-indigo-100">
                    Upgrade to Pro or Enterprise to download the long-form match video.
                  </div>
                ) : null}
                <div className="rounded-xl border border-[#ffffff]/[0.06] bg-[#0e0e1a] px-4 py-3 text-xs text-[#5a5a72] space-y-1">
                  {selectedLongFormClip.output_duration_sec > 0 && (
                    <div>Duration: <span className="text-[#a0a0b8]">{Math.round(selectedLongFormClip.output_duration_sec)}s ({Math.floor(selectedLongFormClip.output_duration_sec / 60)}m {Math.round(selectedLongFormClip.output_duration_sec % 60)}s)</span></div>
                  )}
                  {selectedLongFormClip.output_width > 0 && (
                    <div>Resolution: <span className="text-[#a0a0b8]">{selectedLongFormClip.output_width}×{selectedLongFormClip.output_height}</span></div>
                  )}
                </div>
              </div>
            </div>
          ) : (
            <div className="empty-state">
              <div className="empty-state__icon">
                <Film className="w-6 h-6" />
              </div>
              <h3 className="empty-state__title">No long-form video</h3>
              <p className="empty-state__desc">
                Long-form match video has not been generated for this job. Run the pipeline with long-form assembly enabled.
              </p>
            </div>
          )}
        </>
      )}

      <div className="text-xs text-[#2a2a3e] italic leading-relaxed pt-4 border-t border-[#ffffff]/[0.04]">
        This is not a full calendar scheduler. This is not campaign analytics. This is not multi-user approval workflow.
        It exposes distribution planning and metadata variation clearly within the product UI. It improves operator control
        without claiming full marketing suite functionality.
      </div>
    </div>
  );
}

function normalizeDistributionNotice(reason: string) {
  switch (reason) {
    case 'distribution_plan_not_generated':
      return 'No distribution plan generated for this job yet.';
    case 'metadata_variants_not_generated':
      return 'Metadata variants have not been generated yet.';
    case 'distribution_history_not_generated':
      return 'Distribution history has not been generated yet.';
    case 'distribution_planning_disabled':
      return 'Distribution planning is currently disabled.';
    case 'metadata_variants_disabled':
      return 'Metadata variants are currently disabled.';
    case 'distribution_history_disabled':
      return 'Distribution history is currently disabled.';
    default:
      return reason.replaceAll('_', ' ');
  }
}
