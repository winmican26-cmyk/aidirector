'use client';

import React, { useEffect, useState } from 'react';
import { useAuth } from '@/lib/AuthContext';
import { Job } from '@/lib/types';
import JobCard from './JobCard';
import MetricStat from './MetricStat';
import { LayoutGrid, PlayCircle, CheckCircle, Ban, Loader2, Plus, Film } from 'lucide-react';
import Link from 'next/link';

interface DashboardData {
  total_jobs: number;
  total_clips: number;
  ready_clips: number;
  blocked_clips: number;
  processing: number;
  jobs: Job[];
}

export default function UserDashboard() {
  const { user } = useAuth();
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchDashboard = async () => {
    try {
      const res = await fetch('/api/dashboard');
      if (res.ok) {
        const d = await res.json();
        setData(d);
      }
    } catch (err) {
      console.error('Failed to fetch dashboard:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDashboard();
    const interval = setInterval(fetchDashboard, 15000); // Polling for job progress
    return () => clearInterval(interval);
  }, []);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-24 gap-4">
        <Loader2 className="w-8 h-8 text-sky-400 animate-spin" />
        <p className="text-sm text-slate-400 font-medium">Loading your cockpit...</p>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto px-6 py-10 space-y-10">
      {/* Welcome Header */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-6">
        <div>
          <h1 className="text-3xl font-bold text-white tracking-tight">
            Welcome back, <span className="text-sky-400">{user?.display_name || user?.email?.split('@')[0] || 'Member'}</span>
          </h1>
          <p className="text-slate-400 mt-2 max-w-lg">
            Manage your matches, review indexed moments, and export custom highlights.
          </p>
        </div>
        <Link href="/upload" className="cinematic-button cinematic-button--primary shrink-0">
          <Plus className="w-4 h-4" />
          New Match Upload
        </Link>
      </div>

      {/* Metrics Row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <MetricStat 
          label="Total Matches" 
          value={data?.total_jobs || 0} 
          icon={<LayoutGrid className="w-4 h-4" />}
          tone="info"
        />
        <MetricStat 
          label="Indexed Clips" 
          value={data?.total_clips || 0} 
          icon={<Film className="w-4 h-4" />}
          tone="info"
        />
        <MetricStat 
          label="Ready Highlights" 
          value={data?.ready_clips || 0} 
          icon={<CheckCircle className="w-4 h-4" />}
          tone="success"
        />
        <MetricStat 
          label="Processing" 
          value={data?.processing || 0} 
          icon={<PlayCircle className="w-4 h-4" />}
          tone="warning"
        />
      </div>

      {/* Jobs Grid */}
      <div className="space-y-6">
        <div className="flex items-center justify-between border-b border-white/5 pb-4">
          <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-slate-500">Your Match Archive</h2>
          <span className="text-[10px] font-medium text-slate-600">Auto-refreshing every 15s</span>
        </div>

        {data?.jobs && data.jobs.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {data.jobs.map((job) => (
              <JobCard key={job.job_id} job={job} />
            ))}
          </div>
        ) : (
          <div className="glass-card py-20 flex flex-col items-center justify-center text-center">
            <div className="w-16 h-16 rounded-full bg-slate-800/50 flex items-center justify-center mb-6">
              <Film className="w-8 h-8 text-slate-600" />
            </div>
            <h3 className="text-lg font-semibold text-white">No matches found</h3>
            <p className="text-sm text-slate-400 mt-2 max-w-xs">
              Upload your first football match to start generating smart highlights automatically.
            </p>
            <Link href="/upload" className="mt-6 text-sky-400 hover:text-sky-300 text-sm font-medium flex items-center gap-2">
              <Plus className="w-4 h-4" /> Start your first upload
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}
