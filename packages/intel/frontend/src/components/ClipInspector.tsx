'use client';

import type { ClipData } from '@/lib/types';
import { STATUS_CHIP_CONFIG, EVENT_TYPE_LABELS, CAPTION_MODE_LABELS } from '@/lib/types';
import { AlertTriangle, Ban, EyeOff, Film, Type, Music, Crop, Layout, Check, ChevronDown, ChevronRight, Terminal, Download } from 'lucide-react';
import { useState } from 'react';
import PreviewQualityBadges from './PreviewQualityBadges';
import PreviewStatePanel from './PreviewStatePanel';

interface ClipInspectorProps {
  clip: ClipData;
}

export default function ClipInspector({ clip }: ClipInspectorProps) {
  const chipConfig = STATUS_CHIP_CONFIG[clip.render_status] || STATUS_CHIP_CONFIG.render_failed;
  const [showTechnical, setShowTechnical] = useState(false);

  const getChipClass = () => {
    if (clip.render_status === 'render_succeeded') return 'status-chip--success';
    if (clip.render_status === 'render_succeeded_with_warnings') return 'status-chip--warning';
    if (clip.render_status === 'render_failed') return 'status-chip--error';
    return 'status-chip--muted';
  };

  const isDegraded = clip.render_warnings?.some(w => w.includes('fallback'));

  return (
    <div className="space-y-4 max-h-[calc(100vh-8rem)] overflow-y-auto pr-2">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-[#f0f0f8] font-mono">{clip.candidate_key}</h3>
          <p className="text-[10px] text-[#3a3a4e] mt-0.5 font-mono">{clip.render_plan_id}</p>
        </div>
        <div className="flex flex-col items-end gap-2">
          <span className={`status-chip ${getChipClass()}`}>
            {chipConfig.label}
          </span>
          {clip.export_url || clip.download_url ? (
            <a
              href={clip.export_url || clip.download_url}
              download
              className="inline-flex items-center rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-400 transition shadow-lg shadow-sky-500/10"
            >
              <Download className="w-3.5 h-3.5 mr-1.5" />
              Export This Clip
            </a>
          ) : null}
          {clip.truth_source ? (
            <span className="badge">
              Truth: {clip.truth_source.replaceAll('_', ' ')}
            </span>
          ) : null}
        </div>
      </div>

      {clip.truth_fallback_reason ? (
        <div className="glass-card p-3 border-sky-500/10">
          <div className="text-[11px] uppercase tracking-[0.15em] text-[#7b93ad]">Truth Source</div>
          <p className="mt-2 text-xs text-[#bfd2e7]">
            {clip.truth_source} • {clip.truth_confidence_class}
          </p>
          <p className="mt-2 text-xs text-[#7b93ad]">{clip.truth_fallback_reason}</p>
        </div>
      ) : null}

      <PreviewQualityBadges clip={clip} />
      <PreviewStatePanel clip={clip} />

      {/* Degraded Badge */}
      {isDegraded && (
        <div className="glass-card p-3 border-amber-500/10 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
          <span className="text-xs text-amber-400 font-medium">Fallback render used — quality may be reduced</span>
        </div>
      )}

      {/* Scores Grid */}
      <div className="grid grid-cols-2 gap-2">
        <ScoreCard label="Render QC" value={clip.render_qc_score} />
        <ScoreCard label="QC V2" value={clip.render_qc_score_v2 ?? clip.render_qc_score} />
        <ScoreCard label="Export Priority" value={clip.export_priority_score} />
        <ScoreCard label="Duration" value={clip.output_duration_sec} suffix="s" />
      </div>

      {/* Divider */}
      <div className="divider" />

      {/* Strategies */}
      <div className="glass-card p-4">
        <h4 className="section-title mb-3">Strategies</h4>
        <div className="space-y-2.5 text-xs">
          <div className="flex items-center gap-2.5">
            <Crop className="w-4 h-4 text-[#3a3a4e]" />
            <span className="text-[#5a5a72] w-16 shrink-0">Crop</span>
            <span className="text-[#a0a0b8] font-medium">{clip.crop_strategy}</span>
          </div>
          <div className="flex items-center gap-2.5">
            <Layout className="w-4 h-4 text-[#3a3a4e]" />
            <span className="text-[#5a5a72] w-16 shrink-0">Compose</span>
            <span className="text-[#a0a0b8] font-medium">{clip.composition_strategy}</span>
          </div>
          <div className="flex items-center gap-2.5">
            <Type className="w-4 h-4 text-[#3a3a4e]" />
            <span className="text-[#5a5a72] w-16 shrink-0">Caption</span>
            <span className="text-[#a0a0b8] font-medium">{CAPTION_MODE_LABELS[clip.caption_mode] || clip.caption_mode}</span>
          </div>
          <div className="flex items-center gap-2.5">
            <Film className="w-4 h-4 text-[#3a3a4e]" />
            <span className="text-[#5a5a72] w-16 shrink-0">Event</span>
            <span className="text-[#a0a0b8] font-medium">{EVENT_TYPE_LABELS[clip.event_type] || clip.event_type}</span>
          </div>
        </div>
      </div>

      {/* Caption */}
      {clip.caption_text && clip.caption_mode !== 'text_suppressed_for_visual_clarity' ? (
        <div className="glass-card p-4">
          <h4 className="section-title mb-3">Caption</h4>
          <p className="text-sm text-[#f0f0f8] font-medium leading-relaxed">&ldquo;{clip.caption_text}&rdquo;</p>
          <p className="text-[10px] text-[#3a3a4e] mt-2 font-mono">Style: {clip.caption_style}</p>
        </div>
      ) : (
        <div className="glass-card p-4">
          <h4 className="section-title mb-3">Caption</h4>
          <p className="text-xs text-[#5a5a72] leading-relaxed">
            {clip.caption_mode === 'text_suppressed_for_visual_clarity'
              ? 'Suppressed — no text overlay (visual clarity priority)'
              : 'No caption text'}
          </p>
        </div>
      )}

      <div className="glass-card p-4">
        <h4 className="section-title mb-3">Caption Burn-In</h4>
        <div className="space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-[#5a5a72]">Expected</span>
            <span className="text-[#a0a0b8] font-medium">{clip.caption_expected_count ?? 0}</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[#5a5a72]">Rendered</span>
            <span className="text-[#a0a0b8] font-medium">{clip.caption_rendered_count ?? 0}</span>
          </div>
          <div className="flex items-center justify-between gap-4">
            <span className="text-[#5a5a72]">Status</span>
            <span className="text-[#a0a0b8] font-medium text-right">{clip.caption_render_status || 'unknown'}</span>
          </div>
          {clip.caption_suppression_reason && (
            <div className="flex items-center justify-between gap-4">
              <span className="text-[#5a5a72]">Suppressed</span>
              <span className="text-[#a0a0b8] font-medium text-right">{clip.caption_suppression_reason}</span>
            </div>
          )}
          {clip.caption_render_warning && (
            <div className="flex items-center justify-between gap-4">
              <span className="text-[#5a5a72]">Warning</span>
              <span className="text-amber-400 font-medium text-right">{clip.caption_render_warning}</span>
            </div>
          )}
          {clip.caption_render_failure_stage && clip.caption_render_failure_stage !== 'none' && (
            <div className="flex items-center justify-between gap-4">
              <span className="text-[#5a5a72]">Failure Stage</span>
              <span className="text-red-400 font-medium text-right">{clip.caption_render_failure_stage}</span>
            </div>
          )}
        </div>
      </div>

      {/* Features */}
      <div className="flex flex-wrap gap-2">
        {clip.dynamic_crop_applied && <FeatureBadge icon="crop" label="Dynamic Crop" />}
        {clip.audio_present && <FeatureBadge icon="audio" label="Audio" />}
        {clip.text_render_style && clip.text_render_style !== 'none' && (
          <FeatureBadge icon="text" label="Enhanced Text" />
        )}
        {isDegraded && <FeatureBadge icon="warning" label="Fallback" variant="warning" />}
      </div>

      {/* Warnings */}
      {clip.render_warnings && clip.render_warnings.length > 0 && (
        <div className="glass-card p-4 border-amber-500/10">
          <h4 className="text-[11px] font-bold uppercase tracking-[0.15em] text-amber-400 mb-3 flex items-center gap-2">
            <AlertTriangle className="w-3.5 h-3.5" /> Warnings ({clip.render_warnings.length})
          </h4>
          <ul className="space-y-1.5">
            {clip.render_warnings.map((w, i) => (
              <li key={i} className="text-[11px] text-amber-300/80 flex items-start gap-2">
                <span className="mt-1 w-1 h-1 rounded-full bg-amber-500 shrink-0" />
                <span>{w}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Blockers */}
      {clip.render_blockers && clip.render_blockers.length > 0 && (
        <div className="glass-card p-4 border-red-500/10">
          <h4 className="text-[11px] font-bold uppercase tracking-[0.15em] text-red-400 mb-3 flex items-center gap-2">
            <Ban className="w-3.5 h-3.5" /> Blockers ({clip.render_blockers.length})
          </h4>
          <ul className="space-y-1.5">
            {clip.render_blockers.map((b, i) => (
              <li key={i} className="text-[11px] text-red-300/80 flex items-start gap-2">
                <span className="mt-1 w-1 h-1 rounded-full bg-red-500 shrink-0" />
                <span>{b}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Technical Details (Collapsible) */}
      {clip.normalized_error_code && (
        <div className="glass-card p-4">
          <button
            onClick={() => setShowTechnical(!showTechnical)}
            className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.15em] text-[#5a5a72] hover:text-[#a0a0b8] transition-colors w-full"
          >
            <Terminal className="w-3.5 h-3.5" />
            Technical Details
            {showTechnical ? <ChevronDown className="w-3 h-3 ml-auto" /> : <ChevronRight className="w-3 h-3 ml-auto" />}
          </button>
          {showTechnical && (
            <div className="mt-3 space-y-2 text-[10px] font-mono">
              <div className="flex items-center justify-between">
                <span className="text-[#3a3a4e]">Error Code</span>
                <span className="text-red-400">{clip.normalized_error_code}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[#3a3a4e]">User Message</span>
                <span className="text-[#a0a0b8]">{clip.user_facing_error_message}</span>
              </div>
              {clip.technical_error_details && (
                <div className="pt-2 border-t border-[#ffffff]/[0.04]">
                  <span className="text-[#3a3a4e]">Details</span>
                  <p className="text-[#5a5a72] mt-1 leading-relaxed break-all">{clip.technical_error_details}</p>
                </div>
              )}
              {clip.failure_stage && (
                <div className="flex items-center justify-between">
                  <span className="text-[#3a3a4e]">Failure Stage</span>
                  <span className="text-amber-400">{clip.failure_stage}</span>
                </div>
              )}
              {clip.fallback_mode_used && clip.fallback_mode_used !== 'none' && (
                <div className="flex items-center justify-between">
                  <span className="text-[#3a3a4e]">Fallback Mode</span>
                  <span className="text-amber-400">{clip.fallback_mode_used}</span>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Visual Quality Flags */}
      {clip.visual_quality_flags && clip.visual_quality_flags.length > 0 && (
        <div className="glass-card p-4">
          <h4 className="section-title mb-3">Visual Quality</h4>
          <div className="flex flex-wrap gap-1.5">
            {clip.visual_quality_flags.map((flag, i) => (
              <span key={i} className="text-[10px] px-2 py-1 rounded-lg bg-[#ffffff]/[0.04] text-[#5a5a72] border border-[#ffffff]/[0.06]">
                {flag}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Rationale */}
      {clip.render_execution_rationale && (
        <div className="glass-card p-4">
          <h4 className="section-title mb-3">Rationale</h4>
          <p className="text-xs text-[#5a5a72] leading-relaxed">{clip.render_execution_rationale}</p>
        </div>
      )}

      {/* Honest Limits */}
      <div className="text-[10px] text-[#2a2a3e] italic leading-relaxed pt-3 border-t border-[#ffffff]/[0.04]">
        This is a render plan and export orchestration layer. It is not final video rendering, automatic publishing, or aesthetic perfection. Scores are deterministic and heuristic-based.
      </div>
    </div>
  );
}

function ScoreCard({ label, value, suffix }: { label: string; value: number; suffix?: string }) {
  const displayValue = typeof value === 'number' ? (value >= 1 ? value.toFixed(1) : (value * 100).toFixed(0) + '%') : value;
  const colorClass = value >= 0.7 ? 'text-emerald-400' : value >= 0.45 ? 'text-amber-400' : 'text-red-400';

  return (
    <div className="bg-[#0a0a0f] rounded-xl p-3 text-center border border-[#ffffff]/[0.04]">
      <div className={`text-lg font-bold ${colorClass}`}>
        {displayValue}{suffix}
      </div>
      <div className="text-[9px] text-[#3a3a4e] uppercase mt-1 tracking-wider">{label}</div>
    </div>
  );
}

function FeatureBadge({ icon, label, variant = 'accent' }: { icon: string; label: string; variant?: 'accent' | 'warning' }) {
  const icons: Record<string, React.ReactNode> = {
    crop: <Crop className="w-3 h-3" />,
    audio: <Music className="w-3 h-3" />,
    text: <Type className="w-3 h-3" />,
    warning: <AlertTriangle className="w-3 h-3" />,
  };

  const variantClass = variant === 'warning'
    ? 'bg-amber-500/10 text-amber-400 border-amber-500/15'
    : 'bg-indigo-500/10 text-indigo-400 border-indigo-500/15';

  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[10px] font-medium border ${variantClass}`}>
      {icons[icon]}
      {label}
    </span>
  );
}
