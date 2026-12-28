/**
 * Upload service — orchestrates the file upload pipeline.
 *
 * Drives each queue entry through the state machine: presign → upload →
 * complete → create job. Progress events (UPLOAD_PROGRESS) are dispatched
 * during the R2 upload so the UI can show a real progress bar.
 *
 * All async work happens here. The UploadStudio component and the queue
 * store only manage UI state; they never call API endpoints directly.
 */

import type { Endpoints } from "@/lib/api/endpoints";
import type { UploadDispatchFn } from "@/stores/upload-queue";
import { ApiError } from "@/lib/api/client";
import { getVideoContentType } from "./upload-validation";

export type ProcessUploadResult =
  | { jobId: string; error?: never }
  | { jobId: null; error: string };

/**
 * Process one queue entry: presign → upload → complete → create job.
 *
 * Dispatches state-machine events on the queue entry as each step
 * completes. Returns when the pipeline reaches "analyzing" (the rest
 * is driven by backend workers and job-event polling).
 */
export async function processUpload(
  endpoints: Endpoints,
  entryId: string,
  file: File,
  sport: string,
  dispatch: UploadDispatchFn,
  summaryMinutes: number = 20,
): Promise<ProcessUploadResult> {
  // ── 1. Presign ────────────────────────────────────────────────────────
  dispatch(entryId, { type: "PRESIGN_REQUESTED" });

  let presignResult: { upload_id: string; url: string };
  try {
    presignResult = await endpoints.presignUpload({
      filename: file.name,
      content_type: getVideoContentType(file),
      size_bytes: file.size,
      sport,
    });
  } catch (err: unknown) {
    const msg = errorMessage(err, "Could not prepare upload storage.");
    dispatch(entryId, { type: "PRESIGN_FAILED", error: msg });
    return { jobId: null, error: msg };
  }

  dispatch(entryId, {
    type: "PRESIGN_OK",
    uploadId: presignResult.upload_id,
    presignedUrl: presignResult.url,
  });

  // ── 2. Upload to R2 (with progress) ───────────────────────────────────
  try {
    await uploadFileWithProgress(presignResult.url, file, (bytesUploaded) => {
      dispatch(entryId, { type: "UPLOAD_PROGRESS", bytesUploaded });
    });
  } catch (err: unknown) {
    const msg = errorMessage(err, "File upload failed.");
    dispatch(entryId, { type: "UPLOAD_FAILED", error: msg });
    return { jobId: null, error: msg };
  }

  dispatch(entryId, { type: "UPLOAD_OK" });

  // ── 3. Complete upload + create job ───────────────────────────────────
  try {
    await endpoints.completeUpload(presignResult.upload_id);
  } catch (err: unknown) {
    const msg = errorMessage(err, "Could not verify the uploaded file.");
    dispatch(entryId, { type: "PIPELINE_FAILED", error: msg, stage: "uploaded" });
    return { jobId: null, error: msg };
  }

  let job: Awaited<ReturnType<Endpoints["createJob"]>>;
  try {
    job = await endpoints.createJob({
      upload_id: presignResult.upload_id,
      intent: `analyze_summary_${summaryMinutes}`,
    });
  } catch (err: unknown) {
    const msg = errorMessage(err, "Could not start video processing.");
    dispatch(entryId, { type: "PIPELINE_FAILED", error: msg, stage: "uploaded" });
    return { jobId: null, error: msg };
  }

  // Front-end pipeline states after this point are driven by backend
  // workers and reflected via job-event polling.
  dispatch(entryId, { type: "ANALYSIS_STARTED" });
  return { jobId: job.id };
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    const body = error.body;
    if (body && typeof body === "object" && "detail" in body) {
      const detail = (body as { detail?: unknown }).detail;
      if (typeof detail === "string" && detail.trim()) return detail;
      if (Array.isArray(detail)) {
        const messages = detail
          .map((item) =>
            item && typeof item === "object" && "msg" in item
              ? String((item as { msg: unknown }).msg)
              : "",
          )
          .filter(Boolean);
        if (messages.length) return messages.join("; ");
      }
    }
  }
  return error instanceof Error && error.message ? error.message : fallback;
}

/**
 * Upload a file to a presigned R2 URL with progress tracking.
 * Uses XMLHttpRequest for reliable progress events.
 */
function uploadFileWithProgress(
  url: string,
  file: File,
  onProgress: (bytesUploaded: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url, true);
    xhr.timeout = 14 * 60 * 1000;
    xhr.setRequestHeader("Content-Type", getVideoContentType(file));

    xhr.upload.onprogress = (event: ProgressEvent) => {
      if (event.lengthComputable) {
        onProgress(event.loaded);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve();
      } else {
        reject(new Error(`Upload failed with status ${xhr.status}`));
      }
    };

    xhr.onerror = () => reject(new Error("Network error during upload"));
    xhr.onabort = () => reject(new Error("Upload aborted"));
    xhr.ontimeout = () => reject(new Error("Upload timed out before it completed. Please retry."));

    xhr.send(file);
  });
}
