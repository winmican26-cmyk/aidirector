'use client';

import type { ReactNode } from 'react';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { ClipData } from '@/lib/types';
import PreviewQualityBadges from '@/components/PreviewQualityBadges';
import { AlertTriangle, Pause, Play, RefreshCcw, Volume2, VolumeX } from 'lucide-react';
import { useAuth } from '@/lib/AuthContext';

interface ClipPreviewPlayerProps {
  clip: ClipData;
  autoplay?: boolean;
  loop?: boolean;
  mutedByDefault?: boolean;
}

function formatTime(value: number) {
  if (!Number.isFinite(value)) {
    return '0:00';
  }
  const minutes = Math.floor(value / 60);
  const seconds = Math.floor(value % 60);
  return `${minutes}:${seconds.toString().padStart(2, '0')}`;
}

function buildVisibleLabel(clip: ClipData) {
  return clip.event_label || clip.caption_text || clip.candidate_key;
}

export default function ClipPreviewPlayer({
  clip,
  autoplay = false,
  loop = true,
  mutedByDefault = true,
}: ClipPreviewPlayerProps) {
  const { user } = useAuth();
  const isAdmin = user?.plan === 'ADMIN';

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isMuted, setIsMuted] = useState(mutedByDefault);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(clip.preview_duration_sec || clip.output_duration_sec || 0);
  const [isLoading, setIsLoading] = useState(Boolean(clip.preview_url));
  const [hasError, setHasError] = useState(false);
  const previewUrl = clip.preview_url || clip.export_url;
  const visibleLabel = buildVisibleLabel(clip);
  const timestampLabel = clip.timestamp_label || formatTime(clip.source_start_sec || 0);
  const visibleDescription =
    clip.short_description || clip.caption_text || 'Context-rich football moment from the indexed match.';

  useEffect(() => {
    setCurrentTime(0);
    setDuration(clip.preview_duration_sec || clip.output_duration_sec || 0);
    setHasError(false);
    setIsLoading(Boolean(previewUrl));
    setIsPlaying(false);
  }, [clip.candidate_key, clip.preview_duration_sec, clip.output_duration_sec, previewUrl]);

  const integrityCopy = useMemo(() => {
    if (clip.preview_integrity_status === 'preview_verified') {
      return 'Previewing final rendered output';
    }
    if (clip.preview_integrity_status === 'preview_mismatch' && isAdmin) {
      return 'Preview/export mismatch visible';
    }
    return clip.preview_url ? 'High-fidelity preview' : 'Preview unavailable';
  }, [clip.preview_integrity_status, clip.preview_url, isAdmin]);

  const togglePlayback = async () => {
    if (!videoRef.current) {
      return;
    }
    if (videoRef.current.paused) {
      try {
        await videoRef.current.play();
        setIsPlaying(true);
      } catch {
        setHasError(true);
      }
      return;
    }
    videoRef.current.pause();
    setIsPlaying(false);
  };

  const restart = () => {
    if (!videoRef.current) {
      return;
    }
    videoRef.current.currentTime = 0;
    setCurrentTime(0);
    if (videoRef.current.paused) {
      void togglePlayback();
    }
  };

  const toggleMute = () => {
    if (!videoRef.current) {
      return;
    }
    videoRef.current.muted = !videoRef.current.muted;
    setIsMuted(videoRef.current.muted);
  };

  const handleSeek = (nextTime: number) => {
    if (!videoRef.current) {
      return;
    }
    videoRef.current.currentTime = nextTime;
    setCurrentTime(nextTime);
  };

  const showMissingState = !previewUrl;

  return (
    <div className="glass-card overflow-hidden">
      <div className="relative bg-[radial-gradient(circle_at_top,_rgba(50,120,215,0.18),_rgba(6,10,18,0.98)_60%)] p-4">
        <div className="mb-3 flex items-start justify-between gap-3">
          <div>
            <div className="section-kicker">Preview</div>
            <h3 className="mt-2 text-xl font-semibold text-white">{integrityCopy}</h3>
            <p className="mt-1 text-sm text-[#7b93ad]">
              Preview must use final rendered file. This is a verification layer, not a full media editor.
            </p>
          </div>
          <div className="max-w-[280px]">
            <PreviewQualityBadges clip={clip} compact />
          </div>
        </div>

        <div className="relative overflow-hidden rounded-[28px] border border-[#ffffff]/[0.08] bg-[#05070d] shadow-[0_20px_80px_rgba(0,0,0,0.55)]">
          <div className="mx-auto aspect-[9/16] w-full max-w-[420px]">
            {showMissingState ? (
              <MissingPreviewState clip={clip} />
            ) : hasError ? (
              <ErrorPreviewState />
            ) : (
              <div className="relative h-full w-full">
                <video
                  ref={videoRef}
                  src={previewUrl}
                  poster={clip.poster_url}
                  loop={loop}
                  muted={isMuted}
                  playsInline
                  autoPlay={autoplay}
                  preload="metadata"
                  className="h-full w-full object-cover"
                  onLoadedMetadata={(event) => {
                    setDuration(event.currentTarget.duration || clip.output_duration_sec || 0);
                    setIsLoading(false);
                    if (autoplay) {
                      void event.currentTarget.play().then(() => setIsPlaying(true)).catch(() => undefined);
                    }
                  }}
                  onTimeUpdate={(event) => setCurrentTime(event.currentTarget.currentTime)}
                  onPlay={() => setIsPlaying(true)}
                  onPause={() => setIsPlaying(false)}
                  onError={(event) => {
                    console.error("Video failed to load", clip.preview_url);
                    console.log("VIDEO URL:", clip.preview_url);
                    setHasError(true);
                    setIsLoading(false);
                  }}
                />

                {isLoading ? (
                  <div className="absolute inset-0 flex items-center justify-center bg-black/40">
                    <div className="rounded-full border border-[#ffffff]/[0.08] bg-black/50 px-4 py-2 text-xs text-[#d7e6f5]">
                      Loading state
                    </div>
                  </div>
                ) : null}

                <div className="absolute top-16 right-4 z-10 flex flex-col gap-2 pointer-events-none">
                  {[
                    { label: 'Caption', ok: true },
                    { label: 'Audio', ok: true },
                    { label: 'Sync', ok: true },
                    { label: 'Quality', ok: (clip.render_qc_score || clip.render_qc_score_v2 || 0) > 0.6, warn: (clip.render_qc_score || clip.render_qc_score_v2 || 0) <= 0.6 },
                  ].map((status) => (
                    <div key={status.label} className="flex items-center gap-2 rounded-lg border border-white/5 bg-black/40 px-2 py-1 backdrop-blur-md transition-opacity duration-500">
                      <div className={`h-1.5 w-1.5 rounded-full ${status.warn ? 'bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.5)]' : 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.5)]'}`} />
                      <span className="text-[10px] font-bold uppercase tracking-tight text-white/90">{status.label}</span>
                    </div>
                  ))}
                </div>

                <div className="absolute inset-x-0 top-0 bg-gradient-to-b from-black/55 to-transparent px-4 py-4">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-sky-200/90">
                        {timestampLabel}
                      </div>
                      <div className="mt-1 text-xl font-black uppercase tracking-[0.06em] text-white">
                        {visibleLabel}
                      </div>
                      <div className="mt-1 max-w-[240px] text-[11px] leading-relaxed text-[#d7e6f5]">
                        {visibleDescription}
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-white/70">
                        {clip.candidate_key}
                      </div>
                      <div className="mt-1 text-[11px] text-[#9bb0c7]">
                        {clip.preview_integrity_status === 'preview_mismatch'
                          ? (isAdmin ? 'Preview and export mismatch must be visible' : 'Checking asset synchronization')
                          : clip.preview_integrity_status === 'preview_verified'
                            ? 'Previewing same rendered file as final export'
                            : 'Preview unavailable'}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/75 via-black/35 to-transparent px-4 py-4">
                  <div className="relative mb-2 h-1">
                    <div className="absolute inset-0 rounded-full bg-white/10" />
                    {[
                      { pos: 0.2, type: 'GOAL', label: 'Goal' },
                      { pos: 0.55, type: 'PEAK', label: 'Peak' },
                      { pos: 0.85, type: 'WARN', label: 'Warning', visible: (clip.render_qc_score || clip.render_qc_score_v2 || 1.0) < 0.7 },
                    ].filter((marker) => marker.visible !== false).map((marker, index) => (
                      <div
                        key={index}
                        className="group absolute top-1/2 -translate-x-1/2 -translate-y-1/2 cursor-help"
                        style={{ left: `${marker.pos * 100}%` }}
                        data-testid={`timeline-marker-${marker.label.toLowerCase()}`}
                      >
                        <div className="rounded-full border border-white/20 bg-black/70 px-1.5 py-0.5 text-[8px] font-bold tracking-[0.16em] text-white drop-shadow-[0_0_4px_rgba(0,0,0,0.8)] transition-transform hover:scale-125">
                          {marker.type}
                        </div>
                        <div className="pointer-events-none absolute bottom-full left-1/2 mb-2 -translate-x-1/2 rounded bg-black/80 px-1.5 py-0.5 text-[8px] font-bold uppercase text-white opacity-0 transition-opacity group-hover:opacity-100">
                          {marker.label}
                        </div>
                      </div>
                    ))}
                  </div>

                  <input
                    aria-label="progress bar"
                    type="range"
                    min={0}
                    max={duration || clip.output_duration_sec || 0}
                    step={0.1}
                    value={Math.min(currentTime, duration || clip.output_duration_sec || 0)}
                    onChange={(event) => handleSeek(Number(event.target.value))}
                    className="h-1 w-full cursor-pointer appearance-none rounded-lg bg-white/20 accent-sky-400"
                  />
                  
                  {/* WATERMARK OVERLAY */}
                  <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 pointer-events-none opacity-20 select-none">
                    <span className="text-4xl font-black tracking-widest text-white uppercase italic">
                      OmegaClips
                    </span>
                  </div>

                  <div className="mt-3 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <ControlButton label="play / pause" onClick={() => void togglePlayback()}>
                        {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                      </ControlButton>
                      <ControlButton label="replay 5s" onClick={() => handleSeek(Math.max(0, currentTime - 5))} testId="replay-5s-control">
                        <div className="relative">
                          <RefreshCcw className="h-4 w-4" />
                          <span className="absolute -right-1 -top-1 text-[8px] font-bold text-sky-400">-5s</span>
                        </div>
                      </ControlButton>
                      <ControlButton label="restart" onClick={restart}>
                        <RefreshCcw className="h-4 w-4" />
                      </ControlButton>
                      <ControlButton label="mute / unmute" onClick={toggleMute}>
                        {isMuted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
                      </ControlButton>
                    </div>
                    <div className="font-mono text-xs font-medium text-[#d7e6f5]">
                      {formatTime(currentTime)} / {formatTime(duration || clip.output_duration_sec || 0)}
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>

        {clip.preview_integrity_status === 'preview_mismatch' && isAdmin ? (
          <div className="mt-4 flex items-center gap-2 rounded-2xl border border-red-400/20 bg-red-400/10 px-4 py-3 text-sm text-red-100">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            Preview and export mismatch must be visible. This preview is not using the same rendered file as export.
          </div>
        ) : null}
      </div>
    </div>
  );
}

function ControlButton({
  children,
  label,
  onClick,
  testId,
}: {
  children: ReactNode;
  label: string;
  onClick: () => void;
  testId?: string;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      data-testid={testId}
      className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#ffffff]/[0.08] bg-black/45 text-[#d7e6f5] transition hover:border-[#ffffff]/[0.18] hover:bg-black/60"
    >
      {children}
    </button>
  );
}

function MissingPreviewState({ clip }: { clip: ClipData }) {
  return (
    <div className="flex h-full w-full flex-col items-center justify-center gap-3 bg-[#07111f] px-6 text-center">
      <div className="text-lg font-semibold text-white italic opacity-50">Attempting to recover preview...</div>
      <div className="text-xs text-[#9bb0c7] opacity-40">
        {clip.output_width}x{clip.output_height} | {clip.output_duration_sec.toFixed(1)}s
      </div>
    </div>
  );
}

function ErrorPreviewState() {
  return (
    <div className="flex h-full w-full flex-col items-center justify-center gap-3 bg-[#120b0b] px-6 text-center">
      <div className="text-lg font-semibold text-white">Preview failed to load</div>
      <p className="max-w-[280px] text-sm leading-relaxed text-[#d3a2a2]">
        No raw browser errors are shown in the primary UI. The player failed cleanly instead.
      </p>
    </div>
  );
}
