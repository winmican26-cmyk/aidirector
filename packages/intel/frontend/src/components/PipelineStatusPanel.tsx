'use client';
import type { PipelineStage } from '@/lib/types';
import { CheckCircle2, Loader2, XCircle, Circle } from 'lucide-react';

interface Stage {
  stage: PipelineStage;
  status: 'pending' | 'running' | 'complete' | 'failed';
  label: string;
  progress?: number;
}

interface PipelineStatusPanelProps {
  stages: Stage[];
  isReadyForReview: boolean;
  warnings?: string[];
  currentStageLabel?: string;
  progressPercent?: number;
}

const STAGE_ORDER: PipelineStage[] = ['upload', 'analysis', 'football_intelligence', 'render', 'export_ready'];

export default function PipelineStatusPanel({
  stages,
  isReadyForReview,
  warnings,
  currentStageLabel,
  progressPercent,
}: PipelineStatusPanelProps) {
  const orderedStages = STAGE_ORDER.map((stage) => {
    const found = stages.find((s) => s.stage === stage);
    return {
      stage,
      status: found?.status || 'pending',
      label: found?.label || stageLabel(stage),
      progress: found?.progress,
    };
  });

  return (
    <div className="space-y-3">
      {currentStageLabel ? (
        <div className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 px-4 py-3">
          <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">Current stage</div>
          <div className="mt-2 flex items-center justify-between gap-3">
            <div className="text-sm font-semibold text-white">{currentStageLabel}</div>
            {progressPercent !== undefined ? (
              <div className="text-sm font-medium text-indigo-300">{progressPercent}%</div>
            ) : null}
          </div>
          {progressPercent !== undefined ? (
            <div className="mt-3 h-1.5 bg-[#0a0a0f] rounded-full overflow-hidden">
              <div className="h-full bg-indigo-500 rounded-full" style={{ width: `${Math.max(0, Math.min(100, progressPercent))}%` }} />
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Progress Steps */}
      <div className="space-y-2">
        {orderedStages.map((s, i) => (
          <div key={s.stage} className="flex items-center gap-3">
            {/* Connector Line */}
            {i > 0 && <div className="w-px h-4 bg-[#2a2a3a] ml-4" />}
            {/* Status Icon */}
            <div className="shrink-0">
              {s.status === 'complete' && <CheckCircle2 className="w-5 h-5 text-emerald-400" />}
              {s.status === 'running' && <Loader2 className="w-5 h-5 text-indigo-400 animate-spin" />}
              {s.status === 'failed' && <XCircle className="w-5 h-5 text-red-400" />}
              {s.status === 'pending' && <Circle className="w-5 h-5 text-[#3a3a4a]" />}
            </div>
            {/* Label */}
            <div className="flex-1">
              <p className={`text-sm ${s.status === 'running' ? 'text-indigo-400 font-medium' : s.status === 'complete' ? 'text-emerald-400' : s.status === 'failed' ? 'text-red-400' : 'text-[#606078]'}`}>
                {s.label}
              </p>
              {s.progress !== undefined && s.status === 'running' && (
                <div className="mt-1 h-1 bg-[#0a0a0f] rounded-full overflow-hidden">
                  <div className="h-full bg-indigo-500 rounded-full" style={{ width: `${s.progress}%` }} />
                </div>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* Ready Badge */}
      {isReadyForReview && (
        <div className="card bg-emerald-950/20 border-emerald-700/30 flex items-center gap-2">
          <CheckCircle2 className="w-5 h-5 text-emerald-400" />
          <span className="text-sm font-medium text-emerald-400">Ready for Review</span>
        </div>
      )}

      {/* Warnings */}
      {warnings && warnings.length > 0 && (
        <div className="text-xs text-amber-400/80 space-y-0.5">
          {warnings.map((w, i) => (
            <p key={i}>⚠ {w}</p>
          ))}
        </div>
      )}
    </div>
  );
}

function stageLabel(stage: PipelineStage): string {
  const labels: Record<PipelineStage, string> = {
    upload: 'Upload',
    analysis: 'Analysis',
    football_intelligence: 'Football Intelligence',
    render: 'Render',
    export_ready: 'Export Ready',
  };
  return labels[stage] || stage;
}
