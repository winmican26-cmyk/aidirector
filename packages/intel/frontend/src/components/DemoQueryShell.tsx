'use client';

import type { ReactNode } from 'react';
import { Search, Sparkles } from 'lucide-react';

interface DemoQueryShellProps {
  loading: boolean;
  error: string | null;
  title: string;
  status: string;
  exampleQueries: string[];
  children: ReactNode;
}

export default function DemoQueryShell({
  loading,
  error,
  title,
  status,
  exampleQueries,
  children,
}: DemoQueryShellProps) {
  return (
    <main className="min-h-screen text-white">
      <section className="cinematic-demo-hero border-b border-white/10">
        <div className="mx-auto max-w-7xl px-6 py-14 lg:px-10">
          <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
            <div className="max-w-3xl">
              <div className="cinematic-pill mb-4">
                <Sparkles className="h-4 w-4" />
                Live interactive demo
              </div>

              <h1 className="text-4xl font-semibold tracking-tight md:text-5xl">
                Type what you want. Get the moment.
              </h1>

              <p className="mt-4 max-w-2xl text-lg leading-8 text-slate-300">
                This demo runs on a real preprocessed football match. No upload. No waiting.
                Query goals, saves, buildup, or generate a highlight directly from the result.
              </p>

              <div className="mt-5 flex flex-wrap gap-3 text-sm text-slate-300">
                {exampleQueries.map((query) => (
                  <span key={query} className="cinematic-chip">
                    {query}
                  </span>
                ))}
              </div>
            </div>

            <div className="cinematic-panel w-full max-w-sm px-5 py-4 text-sm text-slate-300">
              <div className="text-xs uppercase tracking-[0.2em] text-slate-400">Demo job</div>
              <div className="mt-2 text-base font-semibold text-white">
                {loading ? 'Loading...' : title}
              </div>
              <div className="mt-1">
                Status: <span className="text-sky-300">{status}</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-6 py-10 lg:px-10">
        {loading ? (
          <div className="cinematic-panel p-8 text-slate-300">
            Loading the demo match...
          </div>
        ) : error ? (
          <div className="rounded-[24px] border border-rose-400/20 bg-rose-400/10 p-8">
            <div className="text-lg font-semibold text-rose-200">Demo unavailable</div>
            <p className="mt-2 text-rose-100/90">{error}</p>
          </div>
        ) : (
          <div className="cinematic-panel p-4 md:p-6">
            <div className="mb-5 flex items-center gap-3">
              <Search className="h-5 w-5 text-sky-300" />
              <div>
                <div className="text-sm uppercase tracking-[0.2em] text-slate-400">Demo query</div>
                <div className="text-base text-white">
                  Query a real indexed match and preview the results instantly.
                </div>
              </div>
            </div>

            {children}
          </div>
        )}
      </section>
    </main>
  );
}
