'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Upload, FileVideo, CheckCircle2, Loader2 } from 'lucide-react';

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || '/api';
const DEFAULT_SOFT_LIMIT_BYTES = 2_147_483_648;
const DEFAULT_HARD_LIMIT_BYTES = 2_362_232_012;
const DEFAULT_SOFT_LIMIT_LABEL = '2.0 GB';
const DEFAULT_HARD_LIMIT_LABEL = '2.2 GB';
const DEFAULT_RETENTION_DAYS = 14;

interface UploadLimits {
  softLimitBytes: number;
  hardLimitBytes: number;
  softLimitLabel: string;
  hardLimitLabel: string;
  retentionDays: number;
}

export default function UploadPage() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [success, setSuccess] = useState<{ jobId: string; warnings: string[] } | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [uploadWarning, setUploadWarning] = useState<string | null>(null);
  const [limits, setLimits] = useState<UploadLimits>({
    softLimitBytes: DEFAULT_SOFT_LIMIT_BYTES,
    hardLimitBytes: DEFAULT_HARD_LIMIT_BYTES,
    softLimitLabel: DEFAULT_SOFT_LIMIT_LABEL,
    hardLimitLabel: DEFAULT_HARD_LIMIT_LABEL,
    retentionDays: DEFAULT_RETENTION_DAYS,
  });

  useEffect(() => {
    const loadSettings = async () => {
      try {
        const res = await fetch(`${API_BASE}/settings`);
        if (!res.ok) return;
        const data = await res.json();
        setLimits({
          softLimitBytes: Number(data.soft_upload_limit_bytes) || DEFAULT_SOFT_LIMIT_BYTES,
          hardLimitBytes: Number(data.max_upload_size_bytes) || DEFAULT_HARD_LIMIT_BYTES,
          softLimitLabel:
            typeof data.soft_upload_limit_label === 'string' ? data.soft_upload_limit_label : DEFAULT_SOFT_LIMIT_LABEL,
          hardLimitLabel:
            typeof data.max_upload_size_label === 'string' ? data.max_upload_size_label : DEFAULT_HARD_LIMIT_LABEL,
          retentionDays: Number(data.retention_days) || DEFAULT_RETENTION_DAYS,
        });
      } catch (err) {
        console.error('Failed to load upload settings', err);
      }
    };
    void loadSettings();
  }, []);

  function formatUploadErrorMessage(data: any, status: number): string {
    return (
      data?.message ||
      data?.detail?.message ||
      data?.error?.message ||
      `Upload failed (${status})`
    );
  }

  const validateFile = (candidate: File) => {
    if (candidate.size > limits.hardLimitBytes) {
      setUploadError(`File too large. Maximum allowed is ${limits.hardLimitLabel}.`);
      return false;
    }
    if (candidate.size > limits.softLimitBytes) {
      const warning = `Large file detected. Files above ${limits.softLimitLabel} may process more slowly.`;
      setWarnings([warning]);
      setUploadWarning(warning);
    } else {
      setWarnings([]);
      setUploadWarning(null);
    }
    setUploadError(null);
    return true;
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const dropped = e.dataTransfer.files[0];
    if (dropped && dropped.type.startsWith('video/')) {
      if (!validateFile(dropped)) return;
      setFile(dropped);
      return;
    }
    setUploadError('Please upload a video file (MP4, MOV, AVI, MKV).');
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0];
    if (!selected) return;
    if (!validateFile(selected)) return;
    setFile(selected);
  };

  const handleSubmit = async () => {
    if (!file) {
      setUploadError('Please select a video file.');
      return;
    }

    setUploading(true);
    setProgress(0);
    setUploadError(null);
    setWarnings([]);
    setUploadWarning(null);

    const formData = new FormData();
    formData.append('video', file);
    if (query.trim()) {
      formData.append('query', query.trim());
    }

    try {
      await new Promise<void>((resolve, reject) => {
        const xhr = new XMLHttpRequest();

        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable) {
            setProgress(Math.round((e.loaded / e.total) * 50));
          }
        };

        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) {
            try {
              const data = JSON.parse(xhr.responseText);
              setProgress(100);
              const nextWarnings = Array.isArray(data.warnings)
                ? data.warnings.filter((warning: unknown): warning is string => typeof warning === 'string')
                : [];
              setWarnings((prev) => [...prev, ...nextWarnings]);
              setSuccess({ jobId: data.job_id, warnings: nextWarnings });
              
              // Trigger session refresh to update credits
              window.dispatchEvent(new Event('omegaclips-auth-changed'));

              setTimeout(() => {
                router.push(`/jobs/${data.job_id}`);
              }, nextWarnings.length > 0 ? 2500 : 1500);
              resolve();
            } catch {
              reject(new Error('Invalid response'));
            }
          } else {
            try {
              const data = JSON.parse(xhr.responseText);
              reject(new Error(formatUploadErrorMessage(data, xhr.status)));
            } catch {
              reject(new Error(`Upload failed (${xhr.status})`));
            }
          }
        };

        xhr.onerror = () => reject(new Error('Network error'));
        xhr.ontimeout = () => reject(new Error('Upload timed out'));

        xhr.open('POST', `${API_BASE}/jobs`);
        xhr.withCredentials = true;
        xhr.timeout = 30 * 60 * 1000; // 30 minutes — large video uploads can be slow
        xhr.send(formData);
      });
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      if (!success) {
        setUploading(false);
      }
    }
  };

  if (success) {
    return (
      <div className="mx-auto max-w-md py-16">
        <div className="glass-card border-emerald-500/10 p-8 text-center">
          <div className="mx-auto mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-emerald-500/10">
            <CheckCircle2 className="h-8 w-8 text-emerald-400" />
          </div>
          <h2 className="mb-2 text-lg font-semibold text-emerald-400">Job Created!</h2>
          <p className="font-mono text-sm text-emerald-300/80">{success.jobId}</p>
          {success.warnings.length > 0 ? (
            <div className="mt-4 rounded-2xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-left text-sm text-amber-100">
              <p className="font-medium">Large file detected. Processing may be slower.</p>
              <p className="mt-1 text-xs text-amber-100/80">{success.warnings.join(' | ')}</p>
            </div>
          ) : null}
          <p className="mt-3 text-xs text-[#5a5a72]">Processing started. Redirecting to job detail...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl space-y-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#f0f0f8]">New Job</h1>
        <p className="mt-1 text-sm text-[#5a5a72]">Upload a source video to generate football highlights.</p>
        <p className="mt-3 text-sm text-slate-400">
          Max upload: {limits.hardLimitLabel} · Soft warning after {limits.softLimitLabel}
        </p>
      </div>

      <div className="divider" />

      <div
        onDragOver={(e) => e.preventDefault()}
        onDrop={handleDrop}
        onClick={() => document.getElementById('file-input')?.click()}
        className={`glass-card cursor-pointer p-12 text-center transition-all duration-200 ${
          file ? 'border-indigo-500/30 bg-indigo-500/5' : 'hover:border-[#ffffff]/[0.1]'
        }`}
      >
        {file ? (
          <div>
            <div className="mx-auto mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-indigo-500/10">
              <FileVideo className="h-8 w-8 text-indigo-400" />
            </div>
            <p className="text-sm font-semibold text-[#f0f0f8]">{file.name}</p>
            <p className="mt-1 text-xs text-[#5a5a72]">{(file.size / (1024 * 1024)).toFixed(1)} MB</p>
            <button
              onClick={(e) => {
                e.stopPropagation();
                setFile(null);
              }}
              className="btn--ghost btn mt-4 text-xs"
            >
              Change file
            </button>
          </div>
        ) : (
          <div>
            <div className="mx-auto mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-[#ffffff]/[0.03]">
              <Upload className="h-8 w-8 text-[#3a3a4e]" />
            </div>
            <p className="text-sm font-semibold text-[#a0a0b8]">Drop a video file or click to browse</p>
            <p className="mt-2 text-xs text-[#3a3a4e]">MP4, MOV, MKV, AVI - up to {limits.hardLimitLabel}</p>
          </div>
        )}
        <input
          id="file-input"
          type="file"
          accept="video/*"
          onChange={handleFileChange}
          className="hidden"
        />
      </div>

      <div className="space-y-3">
        <label htmlFor="query" className="flex items-center gap-2 text-sm font-medium text-[#a0a0b8]">
          <span>What should we look for?</span>
          <span className="rounded-full bg-[#ffffff]/[0.05] px-1.5 py-0.5 text-[10px] uppercase text-[#3a3a4e]">Optional</span>
        </label>
        <textarea
          id="query"
          placeholder="e.g., 'Find all goals and close saves by the home team'"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="w-full rounded-2xl border border-[#ffffff]/[0.08] bg-[#0a0a0f]/[0.5] p-4 text-sm text-[#f0f0f8] placeholder-[#3a3a4e] focus:border-indigo-500/50 focus:outline-none transition-colors"
          rows={3}
        />
        <p className="text-[10px] leading-relaxed text-[#3a3a4e]">
          Providing a search query helps the pipeline prioritize specific events during automated analysis. 
          The system will rank candidates higher if they match your intent.
        </p>
      </div>

      {uploading && (
        <div className="glass-card space-y-3 p-4">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-[#a0a0b8]">Uploading & processing...</span>
            <span className="font-mono text-indigo-400">{Math.round(progress)}%</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-[#0a0a0f]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-indigo-600 to-indigo-400 transition-all duration-300"
              style={{ width: `${progress}%` }}
            />
          </div>
          <p className="text-[10px] text-[#3a3a4e]">This may take several minutes depending on video length.</p>
        </div>
      )}

      {uploadWarning ? (
        <div className="mt-4 rounded-2xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-sm text-amber-100">
          {uploadWarning}
        </div>
      ) : null}

      {uploadError ? (
        <div className="mt-4 rounded-2xl border border-rose-400/20 bg-rose-400/10 px-4 py-3 text-sm text-rose-100">
          {uploadError}
        </div>
      ) : null}

      <div className="flex items-center justify-end gap-3">
        <button onClick={() => router.back()} className="btn--secondary btn">
          Cancel
        </button>
        <button
          onClick={handleSubmit}
          disabled={!file || uploading}
          className="btn--primary btn disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none"
        >
          {uploading ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Processing...
            </>
          ) : (
            <>
              <Upload className="h-4 w-4" />
              Start Processing
            </>
          )}
        </button>
      </div>

      <div className="border-t border-[#ffffff]/[0.04] pt-4 text-xs italic leading-relaxed text-[#2a2a3e]">
        <p className="mb-1">Processing uses deterministic, heuristic-based football intelligence (FI-10 through FI-13) and render composition (RG-1 through RG-8).</p>
        <p className="mb-1">This is not true camera understanding, full subject detection, or broadcaster-grade reframing.</p>
        <p className="mt-2 text-[#3a3a4e]">
          Max upload: {limits.hardLimitLabel} | Soft warning after {limits.softLimitLabel} | Retention: {limits.retentionDays} days
        </p>
      </div>
    </div>
  );
}
