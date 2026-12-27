'use client';

import { useState, useEffect } from 'react';
import { ArrowLeft, Moon, Play, Grid, EyeOff, Download, Loader2 } from 'lucide-react';
import Link from 'next/link';

const API_BASE = '';  // Use proxy rewrite
const DEFAULT_API_BASE_URL = process.env.NEXT_PUBLIC_PROJECT_API_URL || 'http://127.0.0.1:8685';

type ClipSortMode = 'export_priority' | 'qc_score' | 'qc_score_v2' | 'event_type' | 'duration' | 'status';
type ClipGridDensity = 'compact' | 'normal' | 'detailed';

interface AppSettings {
  darkMode: boolean;
  autoplayEnabled: boolean;
  clipGridDensity: ClipGridDensity;
  defaultSortMode: ClipSortMode;
  showBlockedByDefault: boolean;
  showSuppressedByDefault: boolean;
  downloadEnabled: boolean;
  previewMode: boolean;
  apiBaseUrl: string;
}

const DEFAULT_SETTINGS: AppSettings = {
  darkMode: true,
  autoplayEnabled: false,
  clipGridDensity: 'normal',
  defaultSortMode: 'export_priority',
  showBlockedByDefault: false,
  showSuppressedByDefault: false,
  downloadEnabled: true,
  previewMode: false,
  apiBaseUrl: DEFAULT_API_BASE_URL,
};

import { useRouter } from 'next/navigation';
import { useAuth } from '@/lib/AuthContext';

export default function SettingsPage() {
  const { user, loading: authLoading } = useAuth();
  const router = useRouter();
  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!authLoading && !user) {
      router.push('/login');
    }
  }, [user, authLoading, router]);

  useEffect(() => {
    const fetchSettings = async () => {
      try {
        const res = await fetch(`${API_BASE}/api/settings`);
        if (res.ok) {
          const data = await res.json();
          setSettings((prev) => ({
            ...prev,
            previewMode: data.preview_mode ?? prev.previewMode,
            downloadEnabled: data.download_enabled ?? prev.downloadEnabled,
            apiBaseUrl: data.api_base_url ?? prev.apiBaseUrl,
          }));
        }
      } catch (err) {
        console.error('Failed to fetch settings:', err);
      } finally {
        setLoading(false);
      }
    };
    fetchSettings();
  }, []);

  const update = (key: keyof AppSettings, value: AppSettings[keyof AppSettings]) => {
    setSettings((prev) => ({ ...prev, [key]: value }));
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-8 h-8 text-indigo-400 animate-spin" />
      </div>
    );
  }

  return (
    <div className="max-w-2xl mx-auto space-y-8">
      {/* Header */}
      <div>
        <Link href="/" className="text-xs text-[#5a5a72] hover:text-[#a0a0b8] flex items-center gap-1 mb-2 transition-colors">
          <ArrowLeft className="w-3 h-3" /> Back to Dashboard
        </Link>
        <h1 className="text-2xl font-bold text-[#f0f0f8] tracking-tight">Settings</h1>
        <p className="text-sm text-[#5a5a72] mt-1">Configure your workspace preferences.</p>
      </div>

      {/* Divider */}
      <div className="divider" />

      {/* Appearance */}
      <div className="glass-card p-5">
        <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8] mb-4">Appearance</h2>
        <div className="space-y-4">
          <ToggleSetting
            label="Dark Mode"
            description="Use dark interface theme (recommended)."
            checked={settings.darkMode}
            onChange={(v) => update('darkMode', v)}
            icon={<Moon className="w-4 h-4" />}
          />
        </div>
      </div>

      {/* Review */}
      <div className="glass-card p-5">
        <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8] mb-4">Review Workspace</h2>
        <div className="space-y-4">
          <ToggleSetting
            label="Autoplay Previews"
            description="Automatically play clips when selected."
            checked={settings.autoplayEnabled}
            onChange={(v) => update('autoplayEnabled', v)}
            icon={<Play className="w-4 h-4" />}
          />

          <div>
            <label className="text-[10px] font-bold uppercase tracking-[0.15em] text-[#5a5a72] mb-2 block">Clip Grid Density</label>
            <div className="flex items-center gap-2">
              {(['compact', 'normal', 'detailed'] as ClipGridDensity[]).map((density) => (
                <button
                  key={density}
                  onClick={() => update('clipGridDensity', density)}
                  className={`filter-chip ${settings.clipGridDensity === density ? 'filter-chip--active' : 'filter-chip--inactive'}`}
                >
                  <Grid className="w-3.5 h-3.5" />
                  {density.charAt(0).toUpperCase() + density.slice(1)}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="text-[10px] font-bold uppercase tracking-[0.15em] text-[#5a5a72] mb-2 block">Default Sort</label>
            <select
              value={settings.defaultSortMode}
              onChange={(e) => update('defaultSortMode', e.target.value as ClipSortMode)}
              className="input--select input"
            >
              <option value="export_priority">Export Priority</option>
              <option value="qc_score">QC Score</option>
              <option value="qc_score_v2">QC Score V2</option>
              <option value="event_type">Event Type</option>
              <option value="duration">Duration</option>
              <option value="status">Status</option>
            </select>
          </div>
        </div>
      </div>

      {/* Visibility */}
      <div className="glass-card p-5">
        <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8] mb-4">Visibility</h2>
        <div className="space-y-4">
          <ToggleSetting
            label="Show Blocked by Default"
            description="Include blocked clips in the review workspace by default."
            checked={settings.showBlockedByDefault}
            onChange={(v) => update('showBlockedByDefault', v)}
            icon={<EyeOff className="w-4 h-4" />}
          />
          <ToggleSetting
            label="Show Suppressed by Default"
            description="Include suppressed clips in the review workspace by default."
            checked={settings.showSuppressedByDefault}
            onChange={(v) => update('showSuppressedByDefault', v)}
            icon={<EyeOff className="w-4 h-4" />}
          />
        </div>
      </div>

      {/* Export */}
      <div className="glass-card p-5">
        <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8] mb-4">Export</h2>
        <div className="space-y-4">
          <ToggleSetting
            label="Download Enabled"
            description="Allow downloading rendered output files."
            checked={settings.downloadEnabled}
            onChange={(v) => update('downloadEnabled', v)}
            icon={<Download className="w-4 h-4" />}
          />
        </div>
      </div>

      {/* Advanced */}
      <div className="glass-card p-5">
        <h2 className="text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8] mb-4">Advanced</h2>
        <div className="space-y-4">
          <div>
            <label className="text-[10px] font-bold uppercase tracking-[0.15em] text-[#5a5a72] mb-2 block">API Base URL</label>
            <input
              type="text"
              value={settings.apiBaseUrl}
              onChange={(e) => update('apiBaseUrl', e.target.value)}
              className="input font-mono text-xs"
            />
          </div>
          <ToggleSetting
            label="Preview Mode"
            description="Backend mutations may not be fully live. Actions are simulated."
            checked={settings.previewMode}
            onChange={(v) => update('previewMode', v)}
            icon={<Moon className="w-4 h-4" />}
          />
        </div>
      </div>

      {/* Save */}
      <div className="flex items-center justify-end gap-3">
        <button className="btn--secondary btn">Reset Defaults</button>
        <button className="btn--primary btn">Save Settings</button>
      </div>

      {/* Honest Limits */}
      <div className="text-xs text-[#2a2a3e] italic leading-relaxed pt-4 border-t border-[#ffffff]/[0.04]">
        Settings still save locally in this build. Auth, plan state, and credits now persist per signed-in user, but preference sync is still local-only.
      </div>
    </div>
  );
}

function ToggleSetting({ label, description, checked, onChange, icon }: {
  label: string; description: string; checked: boolean; onChange: (v: boolean) => void; icon?: React.ReactNode;
}) {
  return (
    <div className="flex items-center justify-between">
      <div className="flex items-center gap-3">
        {icon && <span className="text-[#3a3a4e]">{icon}</span>}
        <div>
          <p className="text-sm font-medium text-[#a0a0b8]">{label}</p>
          <p className="text-[11px] text-[#3a3a4e] mt-0.5">{description}</p>
        </div>
      </div>
      <button
        onClick={() => onChange(!checked)}
        className={`toggle ${checked ? 'toggle--active' : ''}`}
      >
        <div className="toggle__knob" />
      </button>
    </div>
  );
}
