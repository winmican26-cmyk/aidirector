'use client';

import type { ReactNode } from 'react';
import Link from 'next/link';
import { Film, Play, Search, Sparkles, Wand2 } from 'lucide-react';

export default function HeroLanding() {
  return (
    <main className="landing-page text-white">
      <section className="cinematic-hero-section">
        <div className="cinematic-grid" />
        <div className="cinematic-vignette" />

        <div className="relative mx-auto flex max-w-7xl flex-col gap-14 px-6 py-20 lg:flex-row lg:items-center lg:justify-between lg:px-10 lg:py-24">
          <div className="max-w-3xl">
            <div className="cinematic-pill mb-5">
              <Sparkles className="h-4 w-4" />
              Football clips, highlights, and query-driven editing
            </div>

            <h1 className="cinematic-title max-w-4xl">
              Stop editing.{' '}
              <span className="cinematic-title-accent">Start asking.</span>
            </h1>

            <p className="mt-6 max-w-2xl text-lg leading-8 text-slate-300">
              Upload a match, type what you want, and get vertical clips or full highlight reels.
              Goals, saves, buildup, dribbles, and key moments without scrubbing the whole video.
            </p>

            <div className="mt-8 flex flex-wrap gap-4">
              <Link href="/demo" className="cinematic-button cinematic-button--primary">
                <Play className="h-5 w-5" />
                Try Demo
              </Link>

              <Link href="/upload" className="cinematic-button cinematic-button--ghost">
                <Wand2 className="h-5 w-5" />
                Get Free Credits
              </Link>
            </div>

            <div className="mt-8 flex flex-wrap gap-3 text-sm text-slate-300">
              <span className="cinematic-chip">20 free credits</span>
              <span className="cinematic-chip">No credit card required</span>
              <span className="cinematic-chip">Query-driven highlight generation</span>
            </div>
          </div>

          <div className="w-full max-w-xl">
            <div className="cinematic-panel cinematic-panel--tilted p-5">
              <div className="mb-4 flex items-center gap-2 text-sm uppercase tracking-[0.2em] text-sky-200/80">
                <Search className="h-4 w-4" />
                Query the match
              </div>

              <div className="rounded-[28px] border border-white/10 bg-[#040912]/90 p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
                <div className="rounded-2xl border border-sky-400/20 bg-sky-400/10 px-4 py-4 text-lg text-white shadow-[0_12px_32px_rgba(14,165,233,0.12)]">
                  show me all goals with extra context
                </div>

                <div className="mt-4 grid gap-3">
                  <QuerySuggestion>all goals</QuerySuggestion>
                  <QuerySuggestion>best saves</QuerySuggestion>
                  <QuerySuggestion>bookings</QuerySuggestion>
                </div>

                <div className="mt-5 rounded-2xl bg-[linear-gradient(135deg,#1d4ed8_0%,#0ea5e9_52%,#8b5cf6_100%)] px-5 py-4 text-center font-semibold text-white shadow-[0_24px_50px_rgba(14,165,233,0.24)]">
                  Generate Highlight From This Query
                </div>
              </div>

              <div className="mt-5 grid grid-cols-3 gap-3">
                <StatCard label="Shorts" value="1 credit" />
                <StatCard label="Long-form" value="5 credits" />
                <StatCard label="Max upload" value="2.2 GB" />
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-6 py-16 lg:px-10">
        <div className="mb-10 max-w-3xl">
          <h2 className="text-3xl font-semibold tracking-tight text-white">How it works</h2>
          <p className="mt-3 text-slate-300">
            OmegaClips is built for football. It detects moments, packages them, previews them,
            and lets you query the match like an editor instead of fighting a timeline.
          </p>
        </div>

        <div className="grid gap-6 md:grid-cols-3">
          <FeatureCard
            icon={<Film className="h-6 w-6" />}
            title="Upload a match"
            text="Process full matches and long recordings with a real football-specific pipeline."
          />
          <FeatureCard
            icon={<Search className="h-6 w-6" />}
            title="Ask for the moment"
            text="Goals, saves, buildup, big chances, dribbles, and other indexed football moments."
          />
          <FeatureCard
            icon={<Wand2 className="h-6 w-6" />}
            title="Export instantly"
            text="Preview, compare, export shorts, or generate long-form highlights from the same indexed job."
          />
        </div>
      </section>
    </main>
  );
}

function QuerySuggestion({ children }: { children: ReactNode }) {
  return (
    <button className="rounded-xl border border-white/10 bg-white/5 px-4 py-3 text-left text-slate-200 transition hover:border-sky-400/20 hover:bg-white/10">
      {children}
    </button>
  );
}

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-white/5 p-4">
      <div className="text-xs uppercase tracking-[0.2em] text-slate-400">{label}</div>
      <div className="mt-2 text-lg font-semibold text-white">{value}</div>
    </div>
  );
}

function FeatureCard({
  icon,
  title,
  text,
}: {
  icon: ReactNode;
  title: string;
  text: string;
}) {
  return (
    <div className="cinematic-panel p-6">
      <div className="mb-4 inline-flex rounded-2xl bg-sky-400/10 p-3 text-sky-300">{icon}</div>
      <h3 className="text-xl font-semibold text-white">{title}</h3>
      <p className="mt-3 leading-7 text-slate-300">{text}</p>
    </div>
  );
}
