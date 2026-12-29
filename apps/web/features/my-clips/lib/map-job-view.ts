export const MAX_SHORT_FORM_PER_JOB = 6;
export const MAX_LONG_FORM_PER_JOB = 2;
/**
 * Pure mapper: `JobView` (API composite) → presentation shapes for the
 * My Clips screen (`Clip` / `Project`).
 *
 * Kept dependency-free (no hooks, no network) so it is unit-testable and
 * deterministic. The page wires it to `useJobView` + download infra.
 */
import { formatSeconds } from "@/lib/format";
import type { Clip, Project } from "@/features/my-clips/types";
import type { ClipCandidate, JobView } from "@/lib/api/types";

/** A persisted render output for one candidate. */
export interface ClipExportLink {
  clipId: string;
  renderOutputId: string;
  filename?: string;
  previewUrl?: string;
}

/** Derive the quality score on a 0–10 scale. */
function scoreTo10(candidate: ClipCandidate): number {
  const scores = candidate.scores;
  const final =
    typeof scores?.final_rank_score === "number" ? (scores.final_rank_score as number) : null;
  const source = final ?? candidate.confidence_score ?? candidate.quality_score ?? 0;
  if (!isFinite(source)) return 0;
  return Math.round(source * 10 * 10) / 10;
}

function capitalize(s: string): string {
  return s.replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Human-friendly title from the underlying scene kind, fallback to rank. */
function clipTitle(view: JobView, candidate: ClipCandidate, index: number): string {
  const scene = view.scenes.find((s) => s.id === candidate.scene_id);
  const kind = scene?.kind ? capitalize(scene.kind.replace(/_/g, " ")) : null;
  return kind ? `Clip ${index + 1} · ${kind}` : `Clip ${index + 1}`;
}

function fallbackInfo(candidate: ClipCandidate): {
  label?: string;
  reason?: string;
} {
  const detectionSource = candidate.scores?.detection_source;
  const selectionSource = candidate.scores?.selection_source;
  const reason = candidate.scores?.detection_fallback_reason;
  if (detectionSource === "fallback" || detectionSource === "synthetic" || detectionSource === "reconstructed") {
    return {
      label: `Fallback detection · ${String(detectionSource)}`,
      reason: typeof reason === "string" ? reason : undefined,
    };
  }
  if (detectionSource !== "real" && detectionSource !== undefined) {
    return { label: "Detection source unverified" };
  }
  if (selectionSource === "deterministic_fallback") {
    return {
      label: "Fallback selection",
      reason: typeof candidate.scores?.selection_fallback_reason === "string"
        ? candidate.scores.selection_fallback_reason
        : undefined,
    };
  }
  return {};
}

/** Platforms for a candidate from the director plan, render jobs, or exports. */
function candidatePlatforms(view: JobView, candidateId: string): string[] {
  const selected = view.director_plan?.selected_candidates.find(
    (s) => s.candidate_id === candidateId,
  );
  if (selected?.variants.length) return selected.variants.map((v) => v.platform);
  const renderJobs = view.render_jobs.filter((rj) => rj.candidate_id === candidateId);
  if (renderJobs.length) {
    return [...new Set(renderJobs.filter((rj) => rj.platform !== "long_form").map((rj) => rj.platform))];
  }
  return view.director_plan?.platform_targets ?? [];
}

function formatDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" });
}

/** Pipeline elapsed time from first → last usage event. */
function pipelineDuration(view: JobView): string {
  const events = view.usage_events;
  if (!events.length) return "—";
  const first = new Date(events[0].created_at).getTime();
  const last = new Date(events[events.length - 1].created_at).getTime();
  const secs = (last - first) / 1000;
  if (!isFinite(secs) || secs < 0) return "—";
  return formatSeconds(secs);
}

/**
 * Resolve the persisted render output for a candidate. Prefers a
 * succeeded render job; a succeeded output remains usable even if its
 * export row has not been linked into this JobView yet.
 */
export function findExportLinkForCandidate(
  view: JobView,
  candidateId: string,
): ClipExportLink | null {
  const renderJobs = view.render_jobs
    .filter((rj) => rj.candidate_id === candidateId && rj.platform !== "long_form")
    .sort((a, b) => Number(b.status === "succeeded") - Number(a.status === "succeeded"));
  for (const renderJob of renderJobs) {
    const output = view.render_outputs.find((o) => o.render_job_id === renderJob.id);
    if (!output) continue;
    const artifact = view.exports.find(
      (e) =>
        e.render_output_id === output.id &&
        (e.export_status === "uploaded" || e.export_status === "published"),
    );
    if (!artifact && renderJob.status !== "succeeded") continue;
    return {
      clipId: candidateId,
      renderOutputId: output.id,
      filename: artifact?.filename,
      previewUrl: output.preview_url ?? artifact?.preview_url ?? undefined,
    };
  }
  return null;
}

/** Map a JobView to the gallery's `Clip[]`. One clip per candidate. */
export function mapJobViewToClips(view: JobView): Clip[] {
  return [...view.candidates].sort((a, b) => Number(findExportLinkForCandidate(view, b.id) !== null) - Number(findExportLinkForCandidate(view, a.id) !== null)).slice(0, MAX_SHORT_FORM_PER_JOB).map((candidate, index) => {
    const fallback = fallbackInfo(candidate);
    const hasExport = findExportLinkForCandidate(view, candidate.id) !== null;
    const failedRender = view.render_jobs.some(
      (rj) => rj.candidate_id === candidate.id && rj.status === "failed",
    );

    let status: Clip["status"];
    if (hasExport) status = "ready";
    else if (view.job.status === "failed" || failedRender) status = "failed";
    else status = "processing";

    return {
      id: candidate.id,
      title: clipTitle(view, candidate, index),
      duration: formatSeconds(candidate.t_end - candidate.t_start),
      score: scoreTo10(candidate),
      platforms: candidatePlatforms(view, candidate.id),
      status,
      videoUrl: findExportLinkForCandidate(view, candidate.id)?.previewUrl,
      fallbackLabel: fallback.label,
      fallbackReason: fallback.reason,
      createdAt: formatDate(view.job.created_at),
    };
  });
}

/** Map a JobView to the project summary card. */
export function mapJobViewToProject(view: JobView): Project {
  const platforms =
    view.director_plan?.platform_targets ??
    [...new Set(view.exports.map((e) => e.platform))];
  return {
    videoName: view.upload.filename,
    uploadDate: formatDate(view.upload.created_at),
    clipCount: Math.min(view.candidates.length, MAX_SHORT_FORM_PER_JOB),
    processingTime: pipelineDuration(view),
    platforms,
  };
}
