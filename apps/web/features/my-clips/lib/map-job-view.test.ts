import { describe, expect, it } from "vitest";
import { Fixtures } from "@/lib/api";
import {
  findExportLinkForCandidate,
  mapJobViewToClips,
  mapJobViewToProject,
} from "./map-job-view";

const view = Fixtures.FIXTURE_JOB_VIEW;

describe("mapJobViewToClips", () => {
  it("produces one clip per candidate", () => {
    const clips = mapJobViewToClips(view);
    expect(clips).toHaveLength(view.candidates.length);
  });

  it("maps scores onto a 0–10 scale", () => {
    const clips = mapJobViewToClips(view);
    for (const clip of clips) {
      expect(clip.score).toBeGreaterThanOrEqual(0);
      expect(clip.score).toBeLessThanOrEqual(10);
    }
    // final_rank_score 0.49 → 4.9
    expect(clips[0].score).toBe(4.9);
  });

  it("marks a candidate with an export as ready and one without as processing", () => {
    const clips = mapJobViewToClips(view);
    const withExport = clips.find((c) => c.id === view.candidates[0].id);
    const withoutExport = clips.find((c) => c.id === view.candidates[1].id);
    expect(withExport?.status).toBe("ready");
    expect(withoutExport?.status).toBe("processing");
  });

  it("keeps persisted chunk-two clips ready despite a failed earlier render attempt", () => {
    const candidates = Array.from({ length: 12 }, (_, index) => ({
      ...view.candidates[index % view.candidates.length],
      id: `candidate-${index + 1}`,
    }));
    const renderJobs = [...view.render_jobs];
    const renderOutputs = [...view.render_outputs];
    const exports = [...view.exports];

    for (let index = 6; index < 12; index += 1) {
      const candidateId = candidates[index].id;
      const failedRenderId = `failed-render-${index}`;
      const succeededRenderId = `succeeded-render-${index}`;
      const outputId = `chunk-two-output-${index}`;

      renderJobs.push(
        {
          ...view.render_jobs[0],
          id: failedRenderId,
          candidate_id: candidateId,
          status: "failed" as const,
        },
        {
          ...view.render_jobs[0],
          id: succeededRenderId,
          candidate_id: candidateId,
          status: "succeeded" as const,
        },
      );
      renderOutputs.push({
        ...view.render_outputs[0],
        id: outputId,
        render_job_id: succeededRenderId,
      });
      exports.push({
        ...view.exports[0],
        id: `chunk-two-export-${index}`,
        render_output_id: outputId,
      });
    }

    const chunkedView = {
      ...view,
      candidates,
      render_jobs: renderJobs,
      render_outputs: renderOutputs,
      exports,
    };
    expect(mapJobViewToClips(chunkedView).slice(6).map((clip) => clip.status)).toEqual(
      Array(6).fill("ready"),
    );
  });

  it("marks chunk-two outputs ready when the job succeeded before export rows are linked", () => {
    const candidates = Array.from({ length: 6 }, (_, index) => ({
      ...view.candidates[index % view.candidates.length],
      id: `chunk-two-candidate-${index}`,
    }));
    const renderJobs = candidates.map((candidate, index) => ({
      ...view.render_jobs[0],
      id: `chunk-two-render-${index}`,
      candidate_id: candidate.id,
      status: "succeeded" as const,
    }));
    const renderOutputs = renderJobs.map((renderJob, index) => ({
      ...view.render_outputs[0],
      id: `chunk-two-output-${index}`,
      render_job_id: renderJob.id,
      preview_url: `https://media.example/chunk-two-${index}.mp4`,
    }));
    const chunkedView = {
      ...view,
      candidates,
      render_jobs: renderJobs,
      render_outputs: renderOutputs,
      exports: [],
    };

    expect(mapJobViewToClips(chunkedView).map((clip) => clip.status)).toEqual(
      Array(6).fill("ready"),
    );
    expect(mapJobViewToClips(chunkedView)[0].videoUrl).toBe(
      "https://media.example/chunk-two-0.mp4",
    );
  });

  it("derives a readable title from the scene kind", () => {
    const clips = mapJobViewToClips(view);
    expect(clips[0].title).toMatch(/Goal/i);
  });

  it("maps platforms from the director plan variants", () => {
    const clips = mapJobViewToClips(view);
    expect(clips[0].platforms).toContain("youtube_shorts");
    expect(clips[0].platforms).toContain("tiktok");
    expect(clips[0].platforms).toContain("instagram_reels");
  });

  it("uses the signed preview URL from the persisted export", () => {
    const withPreviewUrl = {
      ...view,
      render_outputs: view.render_outputs.map((output, index) =>
        index === 0 ? { ...output, preview_url: "https://media.example/clip.mp4" } : output,
      ),
    };
    const clip = mapJobViewToClips(withPreviewUrl).find(
      (item) => item.id === view.candidates[0].id,
    );
    expect(clip?.videoUrl).toBe("https://media.example/clip.mp4");
  });

  it("labels fallback detection and deterministic fallback selection", () => {
    const fallbackView = {
      ...view,
      candidates: view.candidates.map((candidate, index) =>
        index === 0
          ? {
              ...candidate,
              scores: {
                ...candidate.scores,
                detection_source: "fallback",
                detection_fallback_reason: "primary detector unavailable",
                selection_source: "deterministic_fallback",
              },
            }
          : candidate,
      ),
    };
    const clip = mapJobViewToClips(fallbackView)[0];
    expect(clip.fallbackLabel).toBe("Fallback detection · fallback");
    expect(clip.fallbackReason).toBe("primary detector unavailable");
  });

  it("does not mistake the long-form match summary for a candidate clip", () => {
    const withSummary = {
      ...view,
      render_jobs: [
        ...view.render_jobs,
        { ...view.render_jobs[0], id: "summary-job", platform: "long_form" },
      ],
      render_outputs: [
        ...view.render_outputs,
        { ...view.render_outputs[0], id: "summary-output", render_job_id: "summary-job" },
      ],
      exports: [
        ...view.exports,
        {
          ...view.exports[0],
          id: "summary-export",
          render_output_id: "summary-output",
          platform: "long_form",
        },
      ],
    };
    const candidateId = view.candidates[0].id;
    expect(findExportLinkForCandidate(withSummary, candidateId)?.renderOutputId).toBe(
      view.render_outputs[0].id,
    );
    expect(mapJobViewToClips(withSummary)[0].platforms).not.toContain("long_form");
  });
});

describe("mapJobViewToProject", () => {
  it("uses the upload filename and candidate count", () => {
    const project = mapJobViewToProject(view);
    expect(project.videoName).toBe(view.upload.filename);
    expect(project.clipCount).toBe(view.candidates.length);
  });

  it("maps platforms from the director plan targets", () => {
    const project = mapJobViewToProject(view);
    expect(project.platforms).toEqual(view.director_plan?.platform_targets);
  });
});

describe("findExportLinkForCandidate", () => {
  it("resolves the render output id and filename for an exported candidate", () => {
    const link = findExportLinkForCandidate(view, view.candidates[0].id);
    expect(link).not.toBeNull();
    expect(link?.renderOutputId).toBe(view.render_outputs[0].id);
    expect(link?.filename).toBe(view.exports[0].filename);
  });

  it("returns null for a candidate with no export", () => {
    const link = findExportLinkForCandidate(view, view.candidates[1].id);
    expect(link).toBeNull();
  });

  it("returns null for an unknown candidate id", () => {
    expect(findExportLinkForCandidate(view, "candidate_missing")).toBeNull();
  });
});
