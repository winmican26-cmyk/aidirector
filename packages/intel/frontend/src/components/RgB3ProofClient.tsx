'use client';

import { useEffect, useMemo, useState } from 'react';

import ClipPreviewPlayer from '@/components/ClipPreviewPlayer';
import type { ClipData } from '@/lib/types';

const PROOF_VIDEO_URL = '/proof/cand_000__rp_000.mp4';

const PROOF_CLIPS: ClipData[] = [
  {
    candidate_key: 'proof_short_balanced',
    render_plan_id: 'proof_short_balanced',
    execution_id: 'proof_short_balanced',
    event_id: 'proof_long_form',
    event_type: 'unresolved_or_ambiguous_action',
    caption_mode: 'single_hook_caption',
    caption_style: 'viral_short_hook',
    caption_text: 'Balanced proof clip',
    render_status: 'render_succeeded',
    export_status: 'ready_for_export',
    output_file_path: PROOF_VIDEO_URL,
    download_url: PROOF_VIDEO_URL,
    output_file_exists: true,
    output_duration_sec: 12,
    output_width: 1080,
    output_height: 1920,
    render_qc_score: 0.92,
    render_qc_score_v2: 0.94,
    export_priority_score: 0.93,
    crop_strategy: 'stable_subject_crop',
    composition_strategy: 'hero_vertical_focus',
    dynamic_crop_applied: true,
    audio_present: true,
    text_render_style: 'cinematic',
    render_blockers: [],
    render_warnings: [],
    visual_quality_flags: [],
    render_execution_rationale: 'Proof clip for preview trust controls.',
    preview_url: PROOF_VIDEO_URL,
    export_url: PROOF_VIDEO_URL,
    preview_integrity_status: 'preview_verified',
    preview_matches_export_output: true,
    preview_file_exists: true,
    preview_duration_sec: 12,
    export_duration_sec: 12,
    caption_status: 'captions_rendered',
    audio_status: 'audio_present',
    render_state: 'render_clean',
    truth_source: 'real',
    truth_confidence_class: 'high_truth',
    variant: 'narrative_balanced',
    is_long_form: true,
  },
  {
    candidate_key: 'proof_short_high_impact',
    render_plan_id: 'proof_short_high_impact',
    execution_id: 'proof_short_high_impact',
    event_id: 'proof_long_form',
    event_type: 'unresolved_or_ambiguous_action',
    caption_mode: 'two_stage_caption',
    caption_style: 'reaction_punch',
    caption_text: 'High impact proof clip',
    render_status: 'render_succeeded',
    export_status: 'ready_for_export',
    output_file_path: PROOF_VIDEO_URL,
    download_url: PROOF_VIDEO_URL,
    output_file_exists: true,
    output_duration_sec: 12,
    output_width: 1080,
    output_height: 1920,
    render_qc_score: 0.95,
    render_qc_score_v2: 0.96,
    export_priority_score: 0.97,
    crop_strategy: 'stable_subject_crop',
    composition_strategy: 'hero_vertical_focus',
    dynamic_crop_applied: true,
    audio_present: true,
    text_render_style: 'cinematic',
    render_blockers: [],
    render_warnings: [],
    visual_quality_flags: [],
    render_execution_rationale: 'Proof clip for high impact variant.',
    preview_url: PROOF_VIDEO_URL,
    export_url: PROOF_VIDEO_URL,
    preview_integrity_status: 'preview_verified',
    preview_matches_export_output: true,
    preview_file_exists: true,
    preview_duration_sec: 12,
    export_duration_sec: 12,
    caption_status: 'captions_rendered',
    audio_status: 'audio_present',
    render_state: 'render_clean',
    truth_source: 'real',
    truth_confidence_class: 'high_truth',
    variant: 'high_impact',
    is_long_form: true,
  },
];

function initialVariantForMode(mode: string): 'narrative_balanced' | 'high_impact' {
  return mode === 'variant' ? 'high_impact' : 'narrative_balanced';
}

function initialNoteForMode(mode: string): string {
  if (mode === 'variant') {
    return 'Variant switched to High Impact.';
  }
  if (mode === 'replay') {
    return 'Preparing replay proof...';
  }
  return 'Markers visible.';
}

export default function RgB3ProofClient({ mode }: { mode: string }) {
  const [activeVariant, setActiveVariant] = useState<'narrative_balanced' | 'high_impact'>(initialVariantForMode(mode));
  const [proofNote, setProofNote] = useState(initialNoteForMode(mode));

  const selectedClip = useMemo(
    () => PROOF_CLIPS.find((clip) => clip.variant === activeVariant) || PROOF_CLIPS[0],
    [activeVariant],
  );

  useEffect(() => {
    let cancelled = false;

    const runReplayProof = async () => {
      if (mode !== 'replay') {
        return;
      }
      await new Promise((resolve) => window.setTimeout(resolve, 1200));
      const video = document.querySelector('video') as HTMLVideoElement | null;
      if (!video || cancelled) {
        return;
      }
      video.currentTime = 8;
      video.dispatchEvent(new Event('timeupdate'));
      await new Promise((resolve) => window.setTimeout(resolve, 200));
      (document.querySelector('[data-testid="replay-5s-control"]') as HTMLButtonElement | null)?.click();
      await new Promise((resolve) => window.setTimeout(resolve, 300));
      if (!cancelled) {
        setProofNote(`Replay control applied: 8.0s -> ${video.currentTime.toFixed(1)}s`);
      }
    };

    void runReplayProof();
    return () => {
      cancelled = true;
    };
  }, [mode]);

  return (
    <main className="min-h-screen bg-[#020611] px-6 py-10 text-white">
      <div className="mx-auto max-w-6xl space-y-6">
        <div className="w-fit rounded-[28px] border border-white/10 bg-white/5 p-6 backdrop-blur-md">
          <p className="text-xs font-bold uppercase tracking-[0.28em] text-sky-300">RG-B3 Proof Route</p>
          <h1 className="mt-3 text-3xl font-semibold">Preview Trust Controls</h1>
          <p className="mt-2 text-sm text-slate-300">
            Mode: <span className="font-mono text-sky-300">{mode}</span>
          </p>
          <p data-testid="proof-note" className="mt-1 text-sm text-slate-200">{proofNote}</p>
          <p data-testid="active-variant" className="mt-1 text-sm text-slate-200">
            Active variant: <span className="font-mono text-sky-300">{activeVariant}</span>
          </p>
          <div className="mt-5 flex w-fit items-center justify-center gap-2 rounded-xl border border-white/5 bg-white/5 p-1">
            <button
              type="button"
              onClick={() => {
                setActiveVariant('narrative_balanced');
                setProofNote('Variant switched to Balanced.');
              }}
              data-testid="variant-toggle-balanced"
              className={`rounded-lg px-4 py-1.5 text-xs font-bold transition-all ${activeVariant === 'narrative_balanced' ? 'bg-sky-500 text-white shadow-lg shadow-sky-500/20' : 'text-[#9aa7b8] hover:text-white'}`}
            >
              Variant 1 (Balanced)
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveVariant('high_impact');
                setProofNote('Variant switched to High Impact.');
              }}
              data-testid="variant-toggle-high-impact"
              className={`rounded-lg px-4 py-1.5 text-xs font-bold transition-all ${activeVariant === 'high_impact' ? 'bg-sky-500 text-white shadow-lg shadow-sky-500/20' : 'text-[#9aa7b8] hover:text-white'}`}
            >
              Variant 2 (High Impact)
            </button>
          </div>
        </div>

        <ClipPreviewPlayer clip={selectedClip} autoplay={false} loop mutedByDefault />
      </div>
    </main>
  );
}
