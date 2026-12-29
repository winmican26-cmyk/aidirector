import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { QuickSetup } from "./QuickSetup";

describe("QuickSetup summary length", () => {
  it("offers 4, 10, 20, and 30 minutes and reports the selected value", () => {
    const onSummaryMinutesChange = vi.fn();
    render(
      <QuickSetup
        videoType={null}
        onVideoTypeChange={vi.fn()}
        platforms={[]}
        onPlatformsChange={vi.fn()}
        clipCount={12}
        onClipCountChange={vi.fn()}
        summaryMinutes={20}
        onSummaryMinutesChange={onSummaryMinutesChange}
        canCreate={false}
      />,
    );

    for (const minutes of [4, 10, 20, 30]) {
      expect(screen.getByRole("button", { name: `${minutes} min summary` })).toBeTruthy();
    }

    fireEvent.click(screen.getByRole("button", { name: "4 min summary" }));
    expect(onSummaryMinutesChange).toHaveBeenCalledWith(4);
  });
});
