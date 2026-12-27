'use client';

import type { Job } from '@/lib/types';
import { STATUS_CHIP_CONFIG } from '@/lib/types';
import { Clock, Film, AlertTriangle, Ban, EyeOff, CheckCircle2 } from 'lucide-react';
import Link from 'next/link';

interface JobCardProps {
  job: Job;
}

export default function JobCard({ job }: JobCardProps) {
  const chipConfig = STATUS_CHIP_CONFIG[job.status] || STATUS_CHIP_CONFIG.processing;

  return (
    <Link href={`/jobs/${job.job_id}`} className="block group">
      <div className="glass-card p-5 cursor-pointer group-hover:border-[#ffffff]/[0.1] transition-all duration-200">
        {/* Header */}
        <div className="flex items-start justify-between mb-4">
          <div className="flex-1 min-w-0">
            <h3 className="text-sm font-semibold text-[#f0f0f8] truncate group-hover:text-indigo-400 transition-colors leading-snug">
              {job.title}
            </h3>
            <p className="text-[11px] text-[#5a5a72] truncate mt-1 font-mono">{job.source_video_name}</p>
          </div>
          <span className={`status-chip ${chipConfig.color} ml-2 shrink-0`}>
            {chipConfig.label}
          </span>
        </div>

        {/* Metrics Row */}
        <div className="grid grid-cols-2 gap-x-4 gap-y-2 mb-4">
          <div className="flex items-center gap-2 text-[11px] text-[#a0a0b8]">
            <Film className="w-3.5 h-3.5 text-[#5a5a72]" />
            <span className="font-medium">{job.total_clips} clips</span>
          </div>
          <div className="flex items-center gap-2 text-[11px] text-emerald-400">
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span className="font-medium">{job.ready_clips} ready</span>
          </div>
          {job.blocked_clips > 0 && (
            <div className="flex items-center gap-2 text-[11px] text-red-400">
              <Ban className="w-3.5 h-3.5" />
              <span className="font-medium">{job.blocked_clips} blocked</span>
            </div>
          )}
          {job.suppressed_clips > 0 && (
            <div className="flex items-center gap-2 text-[11px] text-[#5a5a72]">
              <EyeOff className="w-3.5 h-3.5" />
              <span className="font-medium">{job.suppressed_clips} suppressed</span>
            </div>
          )}
          {job.warning_clips > 0 && (
            <div className="flex items-center gap-2 text-[11px] text-amber-400">
              <AlertTriangle className="w-3.5 h-3.5" />
              <span className="font-medium">{job.warning_clips} warnings</span>
            </div>
          )}
        </div>

        {/* Progress Bar */}
        {job.status === 'processing' && (
          <div className="mb-3">
            <div className="h-1.5 bg-[#0a0a0f] rounded-full overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-indigo-600 to-indigo-400 rounded-full transition-all duration-500"
                style={{ width: `${job.progress_percent}%` }}
              />
            </div>
            <p className="text-[10px] text-[#5a5a72] mt-1.5 font-medium">{job.progress_percent}% complete</p>
          </div>
        )}

        {/* Footer */}
        <div className="flex items-center gap-2 text-[10px] text-[#3a3a4e] pt-3 border-t border-[#ffffff]/[0.04]">
          <Clock className="w-3 h-3" />
          <span>{formatDate(job.updated_at)}</span>
        </div>
      </div>
    </Link>
  );
}

function formatDate(dateStr: string): string {
  if (!dateStr) return 'Unknown';
  try {
    const d = new Date(dateStr);
    const now = new Date();
    const diff = now.getTime() - d.getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return 'Just now';
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    return d.toLocaleDateString();
  } catch {
    return dateStr;
  }
}
