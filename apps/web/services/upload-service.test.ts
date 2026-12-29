import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api/client";
import type { Endpoints } from "@/lib/api/endpoints";
import type { UploadDispatchFn } from "@/stores/upload-queue";
import { processUpload } from "./upload-service";

describe("processUpload", () => {
  it("forwards the selected four-minute summary target to job creation", async () => {
    class SuccessfulXMLHttpRequest {
      upload = {};
      status = 0;
      timeout = 0;
      onload: (() => void) | null = null;
      open = vi.fn();
      setRequestHeader = vi.fn();
      send = vi.fn(() => {
        queueMicrotask(() => {
          this.status = 200;
          this.onload?.();
        });
      });
    }
    vi.stubGlobal("XMLHttpRequest", SuccessfulXMLHttpRequest);
    const createJob = vi.fn().mockResolvedValue({ id: "job-4" });
    const completeUpload = vi.fn().mockResolvedValue(undefined);
    const endpoints = {
      presignUpload: vi.fn().mockResolvedValue({
        upload_id: "upload-4",
        url: "https://storage.example/upload",
      }),
      completeUpload,
      createJob,
    } as unknown as Endpoints;
    const dispatch = vi.fn() as unknown as UploadDispatchFn;

    try {
      const result = await processUpload(
        endpoints,
        "entry-4",
        new File(["video"], "match.mp4", { type: "video/mp4" }),
        "football",
        dispatch,
        4,
      );

      expect(result).toEqual({ jobId: "job-4" });
      expect(completeUpload).toHaveBeenCalledWith("upload-4");
      expect(createJob).toHaveBeenCalledWith({
        upload_id: "upload-4",
        intent: "analyze_summary_4",
      });
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("returns API validation details and dispatches a visible failed state", async () => {
    const endpoints = {
      presignUpload: vi.fn().mockRejectedValue(
        new ApiError(422, { detail: "Unsupported video extension. Use MP4, MOV, or MKV." }),
      ),
    } as unknown as Endpoints;
    const dispatch = vi.fn() as unknown as UploadDispatchFn;
    const file = new File(["video"], "match.mp4", { type: "video/mp4" });

    const result = await processUpload(
      endpoints,
      "entry-1",
      file,
      "football",
      dispatch,
      30,
    );

    expect(result).toEqual({
      jobId: null,
      error: "Unsupported video extension. Use MP4, MOV, or MKV.",
    });
    expect(dispatch).toHaveBeenLastCalledWith("entry-1", {
      type: "PRESIGN_FAILED",
      error: "Unsupported video extension. Use MP4, MOV, or MKV.",
    });
  });
});
