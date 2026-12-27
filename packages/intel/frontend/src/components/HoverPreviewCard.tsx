'use client';

import { useEffect, useRef, useState } from 'react';
import type { ClipData } from '@/lib/types';

interface HoverPreviewCardProps {
  clip: ClipData;
  enabled?: boolean;
}

let activeHoverPreviewCount = 0;
const MAX_ACTIVE_HOVER_PREVIEWS = 2;

export default function HoverPreviewCard({ clip, enabled = true }: HoverPreviewCardProps) {
  const [isHoverPreviewActive, setIsHoverPreviewActive] = useState(false);
  const hoverDelayRef = useRef<number | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const previewUrl = clip.preview_url || clip.export_url;

  useEffect(() => {
    return () => {
      if (hoverDelayRef.current) {
        window.clearTimeout(hoverDelayRef.current);
      }
      if (isHoverPreviewActive) {
        activeHoverPreviewCount = Math.max(0, activeHoverPreviewCount - 1);
      }
    };
  }, [isHoverPreviewActive]);

  const startHoverPreview = () => {
    if (!enabled || !previewUrl) {
      return;
    }
    hoverDelayRef.current = window.setTimeout(async () => {
      if (activeHoverPreviewCount >= MAX_ACTIVE_HOVER_PREVIEWS) {
        return;
      }
      activeHoverPreviewCount += 1;
      setIsHoverPreviewActive(true);
      try {
        await videoRef.current?.play();
      } catch {
        setIsHoverPreviewActive(false);
        activeHoverPreviewCount = Math.max(0, activeHoverPreviewCount - 1);
      }
    }, 180);
  };

  const stopHoverPreview = () => {
    if (hoverDelayRef.current) {
      window.clearTimeout(hoverDelayRef.current);
    }
    if (videoRef.current) {
      videoRef.current.pause();
      videoRef.current.currentTime = 0;
    }
    if (isHoverPreviewActive) {
      activeHoverPreviewCount = Math.max(0, activeHoverPreviewCount - 1);
      setIsHoverPreviewActive(false);
    }
  };

  if (!previewUrl) {
    return (
      <div className="absolute inset-0 flex items-center justify-center bg-[#0a0a0f] border border-[#ffffff]/[0.06] rounded-xl">
        <span className="text-[10px] text-[#5a5a72] italic">Preparing preview...</span>
      </div>
    );
  }

  return (
    <div
      className="absolute inset-0 bg-[#0a0a0f]"
      onPointerEnter={startHoverPreview}
      onPointerLeave={stopHoverPreview}
      aria-label="hover preview starts"
    >
      {clip.poster_url && (
        <img 
          src={clip.poster_url} 
          alt="poster thumbnail" 
          className="absolute inset-0 h-full w-full object-cover" 
        />
      )}
      <video
        ref={videoRef}
        src={previewUrl}
        poster={clip.poster_url}
        muted
        loop
        playsInline
        preload="metadata"
        className={`absolute inset-0 h-full w-full object-cover transition duration-200 ${isHoverPreviewActive ? 'opacity-100' : 'opacity-0'}`}
      />
    </div>
  );
}
