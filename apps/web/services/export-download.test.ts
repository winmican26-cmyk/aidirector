import { describe, it, expect, vi, afterEach } from "vitest";
import { downloadUrl } from "./export-download";

describe("downloadUrl", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("navigates an anchor directly to the presigned URL without fetching", () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    const clicked = vi.fn();
    const anchorClick = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(clicked);

    const result = downloadUrl("https://r2.example/clip.mp4", "clip.mp4");

    expect(fetchMock).not.toHaveBeenCalled();
    expect(anchorClick).toHaveBeenCalled();
    expect(result).toBe(true);
  });
});
