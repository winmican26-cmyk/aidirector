/**
 * Export download service — turns a render output into a browser download.
 *
 * Resolves the 1-hour presigned URL from the API
 * (`GET /api/exports/{id}/url`, signed with
 * `Content-Disposition: attachment`) and navigates a hidden anchor
 * directly to it. Direct navigation streams large files (e.g. the
 * ~331 MB match summary) instead of buffering them via fetch->blob,
 * which silently failed for large exports.
 *
 * Returns `true` when a download was initiated, `false` when the URL
 * could not be resolved (e.g. no live API connection).
 */
import type { Endpoints } from "@/lib/api/endpoints";

export async function downloadExport(
  endpoints: Endpoints | null,
  renderOutputId: string,
  filename?: string,
): Promise<boolean> {
  if (!endpoints) return false;
  try {
    const { url } = await endpoints.getExportUrl(renderOutputId);
    return downloadUrl(url, filename);
  } catch {
    return false;
  }
}

/**
 * Trigger a download by navigating an anchor directly to the presigned
 * URL. Exported separately so it can be unit-tested without an API layer.
 */
export function downloadUrl(url: string, filename?: string): boolean {
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename ?? "clip.mp4";
  anchor.rel = "noopener noreferrer";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  return true;
}
