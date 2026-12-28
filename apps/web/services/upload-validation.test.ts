import { describe, expect, it } from "vitest";
import { getVideoContentType, getVideoValidationError } from "./upload-validation";

describe("video upload validation", () => {
  it("accepts supported formats and normalizes the upload MIME type", () => {
    const mp4 = new File(["video"], "match.mp4", { type: "video/mp4" });
    const mov = new File(["video"], "match.mov", { type: "video/quicktime" });
    const mkv = new File(["video"], "match.mkv", { type: "video/x-matroska" });

    expect(getVideoValidationError(mp4)).toBeNull();
    expect(getVideoContentType(mov)).toBe("video/quicktime");
    expect(getVideoValidationError(mkv)).toBeNull();
  });

  it("rejects unsupported extensions, mismatched MIME types, and oversized files", () => {
    const unsupported = new File(["data"], "match.avi", { type: "video/x-msvideo" });
    const mismatch = new File(["video"], "match.mov", { type: "video/mp4" });
    const oversized = new File(["x"], "match.mp4", { type: "video/mp4" });
    Object.defineProperty(oversized, "size", { value: 2_200_000_001 });

    expect(getVideoValidationError(unsupported)).toMatch(/unsupported/i);
    expect(getVideoValidationError(mismatch)).toMatch(/does not match/i);
    expect(getVideoValidationError(oversized)).toMatch(/2.2 GB/i);
  });
});
