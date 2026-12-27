'use client';

import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, Loader2, Download } from 'lucide-react';
import Link from 'next/link';
import { useParams } from 'next/navigation';

import ExportActions from "@/components/ExportActions";

import ClipGrid from '@/components/ClipGrid';
import ClipInspector from '@/components/ClipInspector';
import ClipPreviewPlayer from '@/components/ClipPreviewPlayer';
import ClipQueryPanel from '@/components/ClipQueryPanel';
import FiltersBar from '@/components/FiltersBar';
import PreviewStrip from '@/components/PreviewStrip';
import { formatTruthStateLabel } from '@/lib/jobState';
import { filterClips, mapBackendJob, mapRenderOutputToClip, sortClips } from '@/lib/mappers';
import type { ClipData, ClipFilters, ClipQueryResponse, ClipSortMode, Job } from '@/lib/types';

const API_BASE = '';

const DEFAULT_FILTERS: ClipFilters = {
  search: '',
  status: 'all',
  eventType: 'all',
  captionMode: 'all',
  minQcScore: null,
  durationRange: null,
  showBlocked: false,
  showSuppressed: false,
  showWarnings: false,
};

export default function ReviewPage() {
  const params = useParams();
  const jobId = params.jobId as string;
  const [clips, setClips] = useState<ClipData[]>([]);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [filters, setFilters] = useState<ClipFilters>(DEFAULT_FILTERS);
  const [sortMode, setSortMode] = useState<ClipSortMode>('export_priority');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [queryText, setQueryText] = useState('');
  const [queryLoading, setQueryLoading] = useState(false);
  const [queryResponse, setQueryResponse] = useState<ClipQueryResponse | null>(null);
  const [billingStatus, setBillingStatus] = useState<any>(null);
  const [activeVariant, setActiveVariant] = useState<string>('narrative_balanced');
  const [queryMode, setQueryMode] = useState<'short' | 'long'>('short');

  const fetchClips = async () => {
    try {
      const [clipsRes, jobRes, billingRes] = await Promise.all([
        fetch(`${API_BASE}/api/jobs/${jobId}/clips`),
        fetch(`${API_BASE}/api/jobs/${jobId}`),
        fetch(`${API_BASE}/api/billing/status`),
      ]);

      if (!clipsRes.ok) throw new Error('Failed to load clips');
      const data = await clipsRes.json();
      const transformed = (data.clips || []).map((clip: any) =>
        mapRenderOutputToClip(
          {
            ...clip,
            render_execution_status: clip.render_status || 'render_failed',
          } as any,
          {
            render_execution_rationale: clip.render_execution_rationale || clip.rationale || '',
            fallback_mode_used: clip.fallback_mode_used || 'none',
            degraded_render_success: clip.degraded_render_success || false,
            export_status: (clip.export_status || 'blocked_from_export') as any,
            event_id: clip.event_id || '',
            text_overlay_plan: clip.text_overlay_plan || [],
            crop_keyframes: clip.crop_keyframes || [],
            failure_stage: clip.failure_stage || 'none',
            normalized_error_code: clip.normalized_error_code || '',
            user_facing_error_message: clip.user_facing_error_message || '',
            technical_error_details: clip.technical_error_details || '',
            variant: clip.variant || '',
            is_long_form: clip.candidate_key?.includes('long_form') || clip.event_type === 'narrative_highlight',
          },
        ),
      );
      setClips(transformed);

      if (jobRes.ok) {
        setJob(mapBackendJob(await jobRes.json() as Record<string, unknown>));
      }
      
      if (billingRes.ok) {
        setBillingStatus(await billingRes.json());
      }

      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load clips');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchClips();
  }, [jobId]);

  useEffect(() => {
    if (!selectedKey && clips.length > 0) {
      setSelectedKey(clips[0].candidate_key);
    }
  }, [clips, selectedKey]);

  const filteredClips = useMemo(() => {
    let result = filterClips(clips, filters);
    result = sortClips(result, sortMode);
    return result;
  }, [clips, filters, sortMode]);
  const queryResultClips = useMemo(() => {
    if (!queryResponse) return [];
    const keyed = new Map(clips.map((clip) => [clip.candidate_key, clip]));
    return queryResponse.results
      .map((result) => keyed.get(result.candidate_key))
      .filter((clip): clip is ClipData => Boolean(clip));
  }, [clips, queryResponse]);

  const selectedClip = clips.find((clip) => clip.candidate_key === selectedKey) || null;
  const readyCount = clips.filter((clip) => clip.export_status?.startsWith('ready')).length;

  useEffect(() => {
    if (
      selectedClip?.is_long_form &&
      (selectedClip.variant === 'narrative_balanced' || selectedClip.variant === 'high_impact')
    ) {
      setActiveVariant(selectedClip.variant);
    }
  }, [selectedClip]);

  const runQuery = async (incomingQuery?: string) => {
    const nextQuery = (incomingQuery ?? queryText).trim();
    if (!nextQuery) return;
    setQueryText(nextQuery);
    setQueryLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/jobs/${jobId}/clip-query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: nextQuery, mode: queryMode }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data?.detail === 'string' ? data.detail : 'Clip query failed');
      }
      setQueryResponse(data as ClipQueryResponse);
      if (data.results?.[0]?.candidate_key) {
        setSelectedKey(data.results[0].candidate_key);
      }
    } catch (err) {
      setQueryResponse({
        job_id: jobId,
        query: nextQuery,
        normalized_query: nextQuery.toLowerCase(),
        intent: {
          intent_label: 'query_failed',
          requested_event_types: [],
          actor_focus: null,
          phase: null,
          minute_threshold: null,
          ordinal_reference: null,
          wants_all: false,
          wants_best: false,
          confidence: 'low',
          reasons: [],
          limitations: [err instanceof Error ? err.message : 'Clip query failed.'],
        },
        results: [],
        summary: {
          overall_confidence: 'low',
          result_count: 0,
          strong_match_count: 0,
          message: 'The query layer could not complete this request.',
        },
      });
    } finally {
      setQueryLoading(false);
    }
  };

  const handleVariantSwitch = (newVariant: string) => {
    setActiveVariant(newVariant);
    if (selectedClip && selectedClip.is_long_form) {
      // Find the sibling variant for the SAME highlight generation
      const sibling = clips.find(c => 
        (c.event_id === selectedClip.event_id || c.candidate_key.split('_v')[0] === selectedClip.candidate_key.split('_v')[0]) && 
        c.variant === newVariant
      );
      if (sibling) {
        setSelectedKey(sibling.candidate_key);
      }
    }
  };

  const [generating, setGenerating] = useState(false);

  const handleGenerateLongForm = async (queryText: string, variant: string) => {
    setGenerating(true);
    try {
      const res = await fetch(`${API_BASE}/api/jobs/${jobId}/generate-highlight`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: queryText, variant }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Generation failed');
      
      alert(`Success: ${data.message}\nEstimated completion: ${data.estimated_completion_sec}s`);
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to trigger generation');
    } finally {
      setGenerating(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-[80vh] items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="h-10 w-10 animate-spin text-sky-400" />
          <p className="text-sm text-[#5a5a72] animate-pulse uppercase tracking-widest font-bold">Initializing Workspace Intelligence...</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex h-[80vh] flex-col items-center justify-center gap-6 p-4 text-center">
        <div className="space-y-2">
          <p className="text-sm font-bold text-red-400 uppercase tracking-widest">FATAL WORKSPACE ERROR</p>
          <h2 className="text-2xl font-bold text-white">{error}</h2>
        </div>
        <Link href="/" className="btn btn--primary inline-flex items-center gap-2">
          <ArrowLeft className="w-4 h-4" />
          Back to Dashboard
        </Link>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1600px] p-4 lg:p-8 space-y-8 animate-in fade-in slide-in-from-bottom-4 duration-700">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.2em] text-[#5a5a72] mb-1">
            <Link href="/" className="hover:text-white transition-colors">Workspace</Link>
            <span>/</span>
            <span className="text-sky-400/80">Review</span>
          </div>
          <h1 className="text-3xl font-extrabold tracking-tight text-white mb-1">
            {job?.title || 'Review Job'}
          </h1>
          <div className="flex items-center gap-3">
            <div className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider ${
              job?.status === 'complete' ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 
              job?.status === 'failed' ? 'bg-red-500/10 text-red-400 border border-red-500/20' : 
              'bg-sky-500/10 text-sky-400 border border-sky-500/20'
            }`}>
              {job?.status || 'Unknown'}
            </div>
            <p className="text-xs text-[#5a5a72] font-mono">{jobId}</p>
            <span className="w-1 h-1 rounded-full bg-[#1e1e2d]"></span>
            <p className="text-xs text-[#5a5a72]">{formatTruthStateLabel(job?.product_safe_truth_state || 'not_safe_for_claims')}</p>
          </div>
        </div>
        
        <div className="flex items-center gap-4">
          <div className="text-right flex items-center gap-6">
            <div>
              <p className="text-[10px] font-bold text-[#3a3a4e] uppercase tracking-widest mb-0.5">Credits Left</p>
              <p className="text-xl font-bold text-sky-400">{billingStatus?.credits_remaining ?? '--'}</p>
            </div>
            <div>
              <p className="text-[10px] font-bold text-[#3a3a4e] uppercase tracking-widest mb-0.5">Ready for Export</p>
              <div className="flex items-baseline gap-2">
                <p className="text-xl font-bold text-white">{readyCount} <span className="text-[#3a3a4e] font-medium text-sm">/ {clips.length}</span></p>
                {readyCount > 0 && billingStatus?.tier !== 'FREE' && (
                  <a 
                    href={`${API_BASE}/api/jobs/${jobId}/download-all`}
                    className="flex items-center gap-1.5 px-3 py-1 bg-sky-500 text-white text-[10px] font-bold rounded-lg hover:bg-sky-400 transition-colors shadow-lg shadow-sky-500/10 ml-2"
                  >
                    <Download className="w-3 h-3" />
                    Download All (ZIP)
                  </a>
                )}
              </div>
            </div>
          </div>
          <div className="h-10 w-px bg-[#ffffff]/[0.04]"></div>
          <div className="flex items-center gap-2">
            <ExportActions
              jobId={jobId}
              selectedExportUrl={selectedClip?.export_url || selectedClip?.download_url || null}
              exportAllUrl={`${API_BASE}/api/jobs/${jobId}/download-all`}
              longFormUrl={clips.find(c => c.is_long_form)?.download_url || null}
              downloadEnabled={billingStatus?.tier !== 'FREE'}
            />
            <button onClick={() => void fetchClips()} className="p-3 rounded-2xl bg-[#ffffff]/[0.02] border border-[#ffffff]/[0.06] hover:bg-[#ffffff]/[0.05] transition group">
              <svg className={`w-5 h-5 text-[#5a5a72] group-hover:text-white transition-transform ${loading ? 'animate-spin' : ''}`} fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
            </button>
          </div>
        </div>
      </div>

      <ClipQueryPanel
        query={queryText}
        loading={queryLoading || generating}
        response={queryResponse}
        resultClips={queryResultClips}
        queryMode={queryMode}
        onQueryChange={setQueryText}
        onQueryModeChange={setQueryMode}
        onSubmit={() => void runQuery()}
        onUseExample={(value) => void runQuery(value)}
        onSelectClip={setSelectedKey}
        onGenerateLongForm={handleGenerateLongForm}
      />

      {/* VARIANT TOGGLE FOR LONG-FORM */}
      {selectedClip?.is_long_form && (
        <div className="flex items-center justify-center gap-2 p-1 bg-white/5 rounded-xl border border-white/5 w-fit mx-auto animate-in fade-in zoom-in duration-300">
           <button 
             onClick={() => handleVariantSwitch('narrative_balanced')}
             data-testid="variant-toggle-balanced"
             className={`px-4 py-1.5 rounded-lg text-xs font-bold transition-all ${activeVariant === 'narrative_balanced' ? 'bg-sky-500 text-white shadow-lg shadow-sky-500/20' : 'text-[#5a5a72] hover:text-white'}`}
           >
             Variant 1 (Balanced)
           </button>
           <button 
             onClick={() => handleVariantSwitch('high_impact')}
             data-testid="variant-toggle-high-impact"
             className={`px-4 py-1.5 rounded-lg text-xs font-bold transition-all ${activeVariant === 'high_impact' ? 'bg-sky-500 text-white shadow-lg shadow-sky-500/20' : 'text-[#5a5a72] hover:text-white'}`}
           >
             Variant 2 (High Impact)
           </button>
        </div>
      )}

      <FiltersBar
        filters={filters}
        sortMode={sortMode}
        onFiltersChange={setFilters}
        onSortChange={setSortMode}
        onReset={() => setFilters(DEFAULT_FILTERS)}
      />

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[1.15fr_0.85fr]">
        <div className="space-y-6">
          {selectedClip ? (
            <>
              <ClipPreviewPlayer clip={selectedClip} autoplay={false} loop mutedByDefault />
              {queryResultClips.length > 0 ? (
                <PreviewStrip
                  clips={queryResultClips}
                  selectedKey={selectedKey}
                  onSelect={setSelectedKey}
                  title="Query-ranked results"
                />
              ) : null}
              <PreviewStrip clips={filteredClips.slice(0, 12)} selectedKey={selectedKey} onSelect={setSelectedKey} title="Quick compare filtered results" />
            </>
          ) : (
            <div className="glass-card p-8 flex flex-col items-center justify-center text-center min-h-[400px]">
              <div className="w-12 h-12 rounded-2xl bg-[#ffffff]/[0.03] flex items-center justify-center mb-3">
                <svg className="w-6 h-6 text-[#3a3a4e]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                </svg>
              </div>
              <p className="text-sm text-[#5a5a72] font-medium">Select a clip to inspect</p>
              <p className="text-xs text-[#3a3a4e] mt-1">Click any clip card to preview and view details</p>
            </div>
          )}
        </div>

        <div className="space-y-6">
          {selectedClip ? <ClipInspector clip={selectedClip} /> : null}
          <ClipGrid clips={filteredClips} selectedKey={selectedKey} onSelect={setSelectedKey} />
        </div>
      </div>

      <div className="text-xs text-[#2a2a3e] italic leading-relaxed pt-4 border-t border-[#ffffff]/[0.04]">
        This is not a full editing interface. Preview is a verification layer, not a full media editor. Some environments may restrict autoplay/hover behavior. It improves inspection and trust without adding trimming or editing controls.
      </div>
    </div>
  );
}
