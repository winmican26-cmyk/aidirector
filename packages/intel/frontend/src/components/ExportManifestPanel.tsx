'use client';

import type { ExportManifest, RenderOutputEntry } from '@/lib/types';
import { AlertTriangle, Ban, CheckCircle2, ChevronDown, ChevronUp, Download, EyeOff, Loader2 } from 'lucide-react';
import { useMemo, useState } from 'react';

const API_BASE = '';

interface ExportManifestPanelProps {
  manifest: ExportManifest;
  downloadEnabled?: boolean;
  jobId?: string;
}

async function downloadFromUrl(url: string, filename: string) {
  const response = await fetch(url);
  if (!response.ok) throw new Error('Download failed');
  const blob = await response.blob();
  const blobUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(blobUrl);
}

export default function ExportManifestPanel({ manifest, downloadEnabled = true, jobId }: ExportManifestPanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<string[]>([]);

  const topOutputs = manifest.top_valid_outputs || [];
  const failedOutputs = manifest.failed_outputs || [];
  const bulkDownloadUrl = manifest.bulk_download_url;
  const selectedDownloadUrl = manifest.selected_download_url || `${API_BASE}/api/jobs/${jobId}/download-selection`;
  const visibleTopOutputs = useMemo(
    () => topOutputs.slice(0, expanded ? undefined : 5),
    [expanded, topOutputs],
  );

  const handleDownload = async (entry: RenderOutputEntry) => {
    if (!jobId || !entry.output_file_path) return;
    const filename = entry.output_file_path.split(/[/\\]/).pop() || `${entry.candidate_key}.mp4`;
    const downloadUrl = `${API_BASE}/api/jobs/${jobId}/download/${filename}`;
    try {
      setDownloading(entry.candidate_key);
      await downloadFromUrl(downloadUrl, filename);
    } catch (err) {
      console.error('Download error:', err);
      alert('Download failed. Please try again.');
    } finally {
      setTimeout(() => setDownloading(null), 1000);
    }
  };

  const handleBulkDownload = async () => {
    if (!bulkDownloadUrl) return;
    try {
      setDownloading('bulk');
      const fullUrl = bulkDownloadUrl.startsWith('http') ? bulkDownloadUrl : `${API_BASE}${bulkDownloadUrl}`;
      await downloadFromUrl(fullUrl, 'clips.zip');
    } catch (err) {
      console.error('Bulk download error:', err);
      alert('Export failed. Please try again.');
    } finally {
      setTimeout(() => setDownloading(null), 1500);
    }
  };

  const handleSelectedDownload = async () => {
    if (!jobId || selectedFiles.length === 0) return;
    try {
      setDownloading('selected');
      const response = await fetch(selectedDownloadUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filenames: selectedFiles }),
      });
      if (!response.ok) throw new Error('Selected export failed');
      const blob = await response.blob();
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = blobUrl;
      link.download = `${jobId}_selected_clips.zip`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(blobUrl);
    } catch (err) {
      console.error('Selected download error:', err);
      alert('Selected export failed. Please try again.');
    } finally {
      setTimeout(() => setDownloading(null), 1200);
    }
  };

  const toggleSelected = (filename: string) => {
    setSelectedFiles((current) =>
      current.includes(filename)
        ? current.filter((value) => value !== filename)
        : [...current, filename].slice(0, 8),
    );
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <MetricStat icon={<CheckCircle2 className="h-4 w-4" />} label="Ready" value={manifest.render_succeeded_count || 0} color="text-emerald-400" />
        <MetricStat icon={<AlertTriangle className="h-4 w-4" />} label="Warnings" value={manifest.render_succeeded_with_warnings_count || 0} color="text-amber-400" />
        <MetricStat icon={<Ban className="h-4 w-4" />} label="Failed" value={(manifest.render_failed_count || 0) + (manifest.render_skipped_blocked_count || 0)} color="text-red-400" />
        <MetricStat icon={<EyeOff className="h-4 w-4" />} label="Suppressed" value={manifest.render_skipped_suppressed_count || 0} color="text-[#5a5a72]" />
      </div>

      {downloadEnabled && topOutputs.length > 0 && (
        <div className="flex flex-col gap-2 sm:flex-row">
          {bulkDownloadUrl && topOutputs.length > 1 && (
            <button onClick={handleBulkDownload} disabled={downloading === 'bulk'} className="btn btn-primary flex flex-1 items-center justify-center gap-2">
              {downloading === 'bulk' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
              Export All ({topOutputs.length})
            </button>
          )}
          <button
            onClick={handleSelectedDownload}
            disabled={downloading === 'selected' || selectedFiles.length === 0}
            className="btn btn--ghost flex flex-1 items-center justify-center gap-2 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {downloading === 'selected' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
            Export Selected ({selectedFiles.length})
          </button>
        </div>
      )}

      {topOutputs.length > 0 && (
        <div className="glass-card p-4">
          <div className="mb-4 flex items-center justify-between gap-3">
            <h3 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8]">Top Export Candidates</h3>
            <span className="text-[10px] text-[#5a5a72]">Select up to 8 clips</span>
          </div>
          <div className="space-y-0">
            {visibleTopOutputs.map((entry, i) => {
              const filename = entry.output_file_path?.split(/[/\\]/).pop() || `${entry.candidate_key}.mp4`;
              const checked = selectedFiles.includes(filename);
              return (
                <div key={entry.execution_id || i} className="flex items-center justify-between border-b border-[#ffffff]/[0.04] py-3 last:border-0">
                  <div className="flex min-w-0 flex-1 items-center gap-3">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleSelected(filename)}
                      className="h-4 w-4 rounded border-[#ffffff]/10 bg-transparent text-sky-400"
                    />
                    <div className="min-w-0">
                      <p className="truncate text-xs font-mono text-[#a0a0b8]">{entry.candidate_key}</p>
                      <p className="mt-0.5 text-[10px] text-[#3a3a4e]">
                        {entry.output_duration_sec?.toFixed(1)}s · {entry.output_width}x{entry.output_height}
                      </p>
                    </div>
                  </div>
                  <div className="ml-3 flex shrink-0 items-center gap-3">
                    <span className="text-xs font-mono text-[#5a5a72]">
                      QC {((entry.render_qc_score_v2 || entry.render_qc_score) * 100).toFixed(0)}%
                    </span>
                    {downloadEnabled && entry.output_file_exists && (
                      <button
                        onClick={() => handleDownload(entry)}
                        disabled={downloading === entry.candidate_key}
                        className="btn btn--ghost p-2"
                        title="Download"
                      >
                        {downloading === entry.candidate_key ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          {topOutputs.length > 5 && (
            <button onClick={() => setExpanded(!expanded)} className="btn btn--ghost mt-3 w-full justify-center text-xs">
              {expanded ? (
                <>
                  <ChevronUp className="h-3 w-3" /> Show less
                </>
              ) : (
                <>
                  <ChevronDown className="h-3 w-3" /> Show all {topOutputs.length}
                </>
              )}
            </button>
          )}
        </div>
      )}

      {failedOutputs.length > 0 && (
        <div className="glass-card border-red-500/10 p-4">
          <h3 className="mb-4 text-xs font-bold uppercase tracking-[0.15em] text-red-400">Failed Outputs ({failedOutputs.length})</h3>
          <div className="space-y-2">
            {failedOutputs.slice(0, 5).map((entry, i) => (
              <div key={i} className="flex items-center justify-between rounded-lg border border-red-500/10 bg-red-500/5 px-3 py-2">
                <span className="truncate text-xs font-mono text-red-300/80">{entry.candidate_key}</span>
                <div className="ml-3 flex shrink-0 items-center gap-1.5">
                  {entry.caption_render_warning ? (
                    <span className="max-w-[180px] truncate rounded-md border border-amber-500/20 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-400">
                      {entry.caption_render_warning}
                    </span>
                  ) : null}
                  {entry.render_blockers?.slice(0, 1).map((blocker, index) => (
                    <span key={index} className="max-w-[140px] truncate rounded-md border border-red-500/20 bg-red-500/20 px-2 py-0.5 text-[10px] font-semibold text-red-400">
                      {blocker}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function MetricStat({ icon, label, value, color }: { icon: React.ReactNode; label: string; value: number; color: string }) {
  return (
    <div className="glass-card flex flex-col items-center p-4">
      <div className="mb-2 opacity-60">{icon}</div>
      <div className={`text-2xl font-bold ${color}`}>{value}</div>
      <div className="mt-1 text-[10px] uppercase tracking-wider text-[#3a3a4e]">{label}</div>
    </div>
  );
}
