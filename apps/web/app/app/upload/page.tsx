"use client";

import { useState, useCallback, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { PageContainer, Typography, AppIcon } from "@/features/design-system";
import { analytics } from "@/services/analytics";
import { processUpload } from "@/services/upload-service";
import { useApi } from "@/lib/api/runtime";
import { useUploadQueue } from "@/stores/upload-queue";
import { toast } from "@/stores/toast-store";
import { HeroUpload } from "@/features/new-clip/components/HeroUpload";
import { RecentUploads } from "@/features/new-clip/components/RecentUploads";
import { OnboardingOverlay } from "@/features/onboarding";
import { QuickSetup } from "@/features/new-clip/components/QuickSetup";
import { HowItWorks } from "@/features/new-clip/components/HowItWorks";
import { HelpCard } from "@/features/new-clip/components/HelpCard";
import { FAQAccordion } from "@/features/new-clip/components/FAQAccordion";
import { Footer } from "@/features/new-clip/components/Footer";
import { PLATFORMS } from "@/features/new-clip/constants/platforms";
import type { VideoType, RecentUpload } from "@/features/new-clip/types";

/**
 * Mock recent uploads — will be replaced by real data in Phase 2.2.
 * Shows "Continue Working" card with last 3 uploads.
 */
const MOCK_RECENT_UPLOADS: RecentUpload[] = [
  {
    id: "1",
    title: "Liverpool vs Chelsea",
    subtitle: "Uploaded yesterday",
    emoji: "⚽",
  },
  {
    id: "2",
    title: "Manchester United Highlights",
    subtitle: "Uploaded 3 days ago",
    emoji: "⚽",
  },
  {
    id: "3",
    title: "The Joe Rogan Experience",
    subtitle: "Uploaded last week",
    emoji: "🎙",
  },
];

/**
 * New Clip page — Screen 1 of the 3-screen creator-first experience.
 * Uses design-system PageContainer and Typography for consistent layout.
 */
export default function NewClipPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [file, setFile] = useState<File | null>(null);
  const [videoType, setVideoType] = useState<VideoType | null>(null);
  const [platforms, setPlatforms] = useState<string[]>(["youtube_shorts"]);
  const [clipCount, setClipCount] = useState(12); const [summaryMinutes, setSummaryMinutes] = useState(20);
  const [loading, setLoading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const { endpoints, mode } = useApi();
  const enqueue = useUploadQueue((state) => state.enqueue);
  const dispatch = useUploadQueue((state) => state.dispatch);

  // Track that user started using the product
  useEffect(() => {
    analytics.track("project_started");
  }, []);

  // Show cancellation toast if returning from cancelled processing
  useEffect(() => {
    if (searchParams.get("cancelled") === "true") {
      toast.warning("Processing cancelled", "You can start a new project whenever you're ready.");
      // Clean up the URL
      window.history.replaceState(null, "", "/app/upload");
    }
  }, [searchParams]);

  // Show offline warning when user tries to upload while offline
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    setOffline(!navigator.onLine);
    const handleOffline = () => setOffline(true);
    const handleOnline = () => setOffline(false);
    window.addEventListener("offline", handleOffline);
    window.addEventListener("online", handleOnline);
    return () => {
      window.removeEventListener("offline", handleOffline);
      window.removeEventListener("online", handleOnline);
    };
  }, []);

  const handleFileSelected = useCallback((f: File | null) => {
    setFile(f);
    setUploadError(null);
    if (!f) return;
    analytics.track("upload_completed", { fileName: f.name, fileSize: f.size });
  }, []);

  const handleCreateClips = useCallback(async () => {
    if (!file) return;
    if (mode !== "live" || !endpoints) {
      toast.error("Processing unavailable", "A live API connection is required to create a job.");
      return;
    }
    setLoading(true);
    analytics.track("processing_started", { clipCount, platforms });
    const entry = enqueue({
      fileName: file.name,
      fileSize: file.size,
      file,
      sport: videoType ?? "football",
      platformTargets: platforms,
    });
    dispatch(entry.id, { type: "FILE_SELECTED", file });
    try {
      const result = await processUpload(
        endpoints,
        entry.id,
        file,
        videoType ?? "football",
        dispatch,
        summaryMinutes,
      );
      if (result.jobId) {
        router.push(`/app/processing?job_id=${encodeURIComponent(result.jobId)}` as never);
      } else {
        const message = result.error ?? "The upload could not be completed.";
        setUploadError(message);
        toast.error("Upload failed", message);
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : "The video could not be prepared.";
      setUploadError(message);
      toast.error("Upload failed", message);
    } finally {
      setLoading(false);
    }
  }, [dispatch, endpoints, enqueue, file, clipCount, mode, platforms, router, videoType, summaryMinutes]);

  return (
    <PageContainer className="space-y-12 md:space-y-16">
      {/* Offline warning */}
      {offline && (
        <div
          className="flex items-center gap-3 rounded-2xl border border-[color:var(--color-status-warning)]/30 bg-[color:var(--color-status-warning)]/10 px-5 py-4"
          role="alert"
        >
          <AppIcon name="alertCircle" size="md" className="text-[color:var(--color-status-warning)] shrink-0" />
          <div>
            <p className="text-sm font-semibold text-[color:var(--color-status-warning)]">You&apos;re offline</p>
            <p className="text-sm text-[color:var(--color-text-secondary)]">
              Uploads are disabled until your connection is restored. Your projects will be
              saved locally.
            </p>
          </div>
        </div>
      )}

      {/* 1. Hero + Upload */}
      <HeroUpload file={file} onFileSelected={handleFileSelected} />
      {uploadError && (
        <div role="alert" className="rounded-xl border border-[color:var(--color-status-failed)]/30 bg-[color:var(--color-status-failed)]/10 px-4 py-3 text-sm text-[color:var(--color-status-failed)]">
          {uploadError}
        </div>
      )}

      {/* 2. Recent Uploads — "Continue Working" */}
      <RecentUploads uploads={MOCK_RECENT_UPLOADS} />

      {/* 3. Quick Setup */}
      <QuickSetup
        videoType={videoType}
        onVideoTypeChange={setVideoType}
        platforms={PLATFORMS}
        onPlatformsChange={setPlatforms}
        clipCount={clipCount}
        onClipCountChange={setClipCount} summaryMinutes={summaryMinutes} onSummaryMinutesChange={setSummaryMinutes}
        canCreate={file !== null}
        loading={loading}
        onCreateClips={handleCreateClips}
      />

      {/* 4. How It Works */}
      <HowItWorks />

      {/* 5. Need Help? + FAQ — side by side on desktop */}
      <div className="grid grid-cols-1 lg:grid-cols-5 gap-8">
        <div className="lg:col-span-2">
          <HelpCard />
        </div>
        <div className="lg:col-span-3">
          <FAQAccordion />
        </div>
      </div>

      {/* 6. Empty-state encouragement — only when no recent uploads */}
      {MOCK_RECENT_UPLOADS.length === 0 && (
        <Typography variant="small" className="text-center">
          Upload your first video to get started. We&apos;ll turn it into
          platform-ready clips in minutes.
        </Typography>
      )}

      {/* 7. Footer */}
      <Footer />

      {/* First-run onboarding overlay */}
      <OnboardingOverlay dismissOnInteraction={file !== null} />
      {file !== null && (
        <div className="fixed inset-x-4 bottom-4 z-50 mx-auto flex max-w-3xl items-center justify-between gap-4 rounded-2xl border border-emerald-400/40 bg-neutral-900/95 p-4 shadow-2xl backdrop-blur lg:left-72">
          <div className="min-w-0">
            <p className="truncate font-semibold text-white">{file.name}</p>
            <p className="text-sm text-neutral-400">Ready to upload</p>
          </div>
          <button type="button" onClick={handleCreateClips} disabled={loading} className="shrink-0 rounded-xl bg-emerald-400 px-6 py-3 font-bold text-neutral-950 transition hover:bg-emerald-300 disabled:cursor-not-allowed disabled:opacity-50">
            {loading ? 'Uploading...' : 'Upload & Create My Clips'}
          </button>
        </div>
      )}
    </PageContainer>
  );
}
