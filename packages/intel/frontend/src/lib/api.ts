// RG-6: API client layer
// Wires to existing API facade routes (Batch 112) and UI binding contract (Batch 110)
import type {
  Job,
  ClipData,
  RenderOutputEntry,
  ExportManifest,
  OperatorDashboardSummary,
  PipelineStage,
  ApiResponse,
  DistributionManifest,
  MetadataVariantsSummary,
  DistributionHistorySummary,
} from './types';

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || '/api';

async function request<T>(path: string, options?: RequestInit): Promise<ApiResponse<T>> {
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      ...options,
    });
    if (!res.ok) {
      return { data: {} as T, error: `HTTP ${res.status}: ${res.statusText}` };
    }
    const json = await res.json();
    return { data: json as T };
  } catch (err) {
    return { data: {} as T, error: err instanceof Error ? err.message : 'Unknown error' };
  }
}

// ─── Jobs API ─────────────────────────────────────────────────
export async function listJobs(): Promise<ApiResponse<Job[]>> {
  return request<Job[]>('/jobs');
}

export async function getJob(jobId: string): Promise<ApiResponse<Job>> {
  return request<Job>(`/jobs/${jobId}`);
}

export async function createJob(payload: {
  source_video_path: string;
  title?: string;
  profile?: string;
}): Promise<ApiResponse<{ job_id: string }>> {
  return request('/jobs', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

// ─── Pipeline Status ──────────────────────────────────────────
export async function getPipelineStatus(jobId: string): Promise<ApiResponse<{
  stages: { stage: PipelineStage; status: string; label: string; progress?: number }[];
  warnings: string[];
  is_ready_for_review: boolean;
}>> {
  // Pipeline status is embedded in the job detail response
  return request(`/jobs/${jobId}`);
}

// ─── Clips / Review ───────────────────────────────────────────
export async function listClips(jobId: string): Promise<ApiResponse<ClipData[]>> {
  return request<ClipData[]>(`/jobs/${jobId}/clips`);
}

export async function getClipDetail(jobId: string, candidateKey: string): Promise<ApiResponse<ClipData>> {
  return request<ClipData>(`/jobs/${jobId}/clips/${candidateKey}`);
}

// ─── Export Manifest ──────────────────────────────────────────
export async function getExportManifest(jobId: string): Promise<ApiResponse<ExportManifest>> {
  return request<ExportManifest>(`/jobs/${jobId}/export-manifest`);
}

export async function getRenderOutputRegistry(jobId: string): Promise<ApiResponse<{
  output_registry_entries: RenderOutputEntry[];
  top_valid_outputs: RenderOutputEntry[];
  failed_outputs: RenderOutputEntry[];
}>> {
  return request(`/jobs/${jobId}/render-output-registry`);
}

export async function getDistributionPlan(jobId: string): Promise<ApiResponse<DistributionManifest>> {
  return request<DistributionManifest>(`/jobs/${jobId}/distribution-plan`);
}

export async function getMetadataVariants(jobId: string): Promise<ApiResponse<MetadataVariantsSummary>> {
  return request<MetadataVariantsSummary>(`/jobs/${jobId}/metadata-variants`);
}

export async function getDistributionHistory(jobId: string): Promise<ApiResponse<DistributionHistorySummary>> {
  return request<DistributionHistorySummary>(`/jobs/${jobId}/distribution-history`);
}

// ─── Operator Dashboard ───────────────────────────────────────
export async function getOperatorDashboard(): Promise<ApiResponse<OperatorDashboardSummary>> {
  return request<OperatorDashboardSummary>('/dashboard');
}

// ─── Upload ───────────────────────────────────────────────────
export async function uploadVideo(
  file: File,
  onProgress?: (percent: number) => void,
): Promise<ApiResponse<{ file_path: string }>> {
  const formData = new FormData();
  formData.append('video', file);

  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_BASE}/jobs`);
    xhr.withCredentials = true;

    if (onProgress) {
      xhr.upload.addEventListener('progress', (e) => {
        if (e.lengthComputable) {
          onProgress(Math.round((e.loaded / e.total) * 100));
        }
      });
    }

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve({ data: JSON.parse(xhr.responseText) });
        } catch {
          resolve({ data: { file_path: '' }, error: 'Invalid response' });
        }
      } else {
        resolve({ data: { file_path: '' }, error: `Upload failed: ${xhr.status}` });
      }
    };

    xhr.onerror = () => {
      resolve({ data: { file_path: '' }, error: 'Network error' });
    };

    xhr.send(formData);
  });
}

// ─── Actions (UI Action Contract / Batch 111) ────────────────
export async function selectClipForExport(
  jobId: string,
  candidateKey: string,
  selected: boolean,
): Promise<ApiResponse<{ success: boolean }>> {
  return request(`/jobs/${jobId}/clips/${candidateKey}/export`, {
    method: selected ? 'POST' : 'DELETE',
  });
}

export async function downloadOutput(
  jobId: string,
  filename: string,
): Promise<ApiResponse<{ download_url: string }>> {
  return request(`/jobs/${jobId}/download/${filename}`);
}

// ─── Preview Mode Helper ──────────────────────────────────────
export const isPreviewMode = (): boolean => {
  return process.env.NEXT_PUBLIC_PREVIEW_MODE === 'true';
};
