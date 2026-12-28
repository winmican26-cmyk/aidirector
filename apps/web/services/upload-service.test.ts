import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api/client";
import type { Endpoints } from "@/lib/api/endpoints";
import type { UploadDispatchFn } from "@/stores/upload-queue";
import { processUpload } from "./upload-service";

describe("processUpload", () => {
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
