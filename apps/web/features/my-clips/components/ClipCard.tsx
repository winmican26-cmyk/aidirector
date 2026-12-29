"use client";

import { memo, useState } from "react";
import { cn } from "@/features/design-system/utils/cn";
import {
  StatusBadge,
  PlatformBadge,
  Button,
  Card,
  AppIcon,
} from "@/features/design-system";
import type { Clip } from "../types";

interface ClipCardProps {
  clip: Clip;
  onPreview: (clip: Clip) => void;
  onDownload: (clip: Clip) => void;
  onPlayInline?: (clip: Clip) => Promise<string | null>;
  className?: string;
}

/**
 * ClipCard — a gallery card for a single generated clip.
 *
 * Shows thumbnail placeholder, title, duration, platform badges,
 * quality score, status, and action buttons (Preview / Download / More).
 *
 * Clicking the card body opens the preview panel.
 */
export const ClipCard = memo(function ClipCard({
  clip,
  onPreview,
  onDownload,
  onPlayInline,
  className,
}: ClipCardProps) {
  const [inlineSrc, setInlineSrc] = useState<string | null>(null);
  const [loadingInline, setLoadingInline] = useState(false);
  const playInline = async (event: React.MouseEvent) => {
    event.stopPropagation();
    if (!onPlayInline || loadingInline) return;
    setLoadingInline(true);
    try { const url = await onPlayInline(clip); if (url) setInlineSrc(url); } finally { setLoadingInline(false); }
  };
  return (
    <Card
      hoverable
      onClick={() => onPreview(clip)}
      className={cn("flex flex-col", className)}
    >
      <div className="aspect-[9/16] max-h-[420px] w-full bg-black rounded-xl bg-[color:var(--color-surface-3)] border border-[color:var(--color-border-soft)] flex items-center justify-center mb-4 overflow-hidden">
        {inlineSrc ? (
            <video autoPlay src={inlineSrc ?? undefined} poster={clip.thumbnailUrl || undefined} controls preload="metadata" playsInline aria-label={clip.title} className="h-full w-full object-contain bg-black" onClick={(event) => event.stopPropagation()} />
          ) : clip.status === "ready" && onPlayInline ? (
            <button type="button" onClick={playInline} aria-label={`Play ${clip.title}`} className="relative block h-full w-full">
              {clip.thumbnailUrl ? <img src={clip.thumbnailUrl} alt={clip.title} className="h-full w-full object-cover" /> : null}
              <span className="absolute inset-0 flex items-center justify-center text-5xl text-white drop-shadow">{loadingInline ? "…" : "▶"}</span>
            </button>
          ) : clip.thumbnailUrl ? (
          <img src={clip.thumbnailUrl} alt="" className="h-full w-full object-cover" loading="lazy" />
        ) : (
          <div className="text-center">
            <AppIcon name="film" size="2xl" className="text-[color:var(--color-text-muted)] mx-auto mb-1" />
            <span className="text-[11px] font-medium text-[color:var(--color-text-tertiary)] block">{clip.duration}</span>
          </div>
        )}
      </div>

      {/* Title + score row */}
      <div className="flex items-start justify-between gap-2 mb-3">
        <h3 className="text-sm font-semibold text-[color:var(--color-text-primary)] leading-snug">
          {clip.title}
        </h3>
        <span className="shrink-0 flex items-center gap-1 text-xs font-semibold text-[color:var(--color-text-secondary)] bg-[color:var(--color-surface-2)] rounded-md px-1.5 py-0.5">
          <span className="text-[color:var(--color-accent-gold)]">&#9733;</span>
          {clip.score.toFixed(1)}
        </span>
      </div>

      {/* Platform badges */}
      <div className="flex flex-wrap gap-1.5 mb-3">
        {clip.platforms.map((p) => (
          <PlatformBadge key={p} platform={p} />
        ))}
      </div>

      {/* Status */}
      <div className="mb-4">
        <StatusBadge status={clip.status} />
        {clip.fallbackLabel && (
          <p
            className="mt-2 text-xs text-amber-300"
            title={clip.fallbackReason}
            aria-label={clip.fallbackReason ? `${clip.fallbackLabel}: ${clip.fallbackReason}` : clip.fallbackLabel}
          >
            {clip.fallbackLabel}
          </p>
        )}
      </div>

      {/* Actions */}
      <div className="mt-auto flex items-center gap-2">
        <Button
          size="sm"
          variant="primary"
          onClick={(e) => {
            e.stopPropagation();
            onPreview(clip);
          }}
          className="flex-1"
        >
          <AppIcon name="play" size="sm" />
          Preview
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={(e) => {
            e.stopPropagation();
            onDownload(clip);
          }}
          className="flex-1"
        >
          <AppIcon name="download" size="sm" />
          Download
        </Button>
      </div>
    </Card>
  );
});
