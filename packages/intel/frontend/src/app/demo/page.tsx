"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, Loader2, Search } from "lucide-react";

import ClipPreviewPlayer from "@/components/ClipPreviewPlayer";
import type { ClipData, ClipQueryMatch, ClipQueryResponse } from "@/lib/types";

const DEMO_JOB_ID = "demo_90min";

type DemoMediaAsset = {
  label: string;
  filename: string;
  preview_url: string;
  download_url: string;
  before_seconds?: number;
  after_seconds?: number;
  event_label?: string;
};

export default function DemoPage() {
  const [allClips, setAllClips] = useState<ClipData[]>([]);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"short" | "long">("short");
  const [loading, setLoading] = useState(true);
  const [queryLoading, setQueryLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<ClipQueryResponse | null>(null);
  const [resultClips, setResultClips] = useState<ClipData[]>([]);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [isUpgradeModalOpen, setIsUpgradeModalOpen] = useState(false);
  const [longFormAsset, setLongFormAsset] = useState<DemoMediaAsset | null>(null);
  const [contextAsset, setContextAsset] = useState<DemoMediaAsset | null>(null);

  const examples = useMemo(
    () => [
      "All Goals",
      "Best Saves",
      "Dribbles",
      "Big Chances",
      "Last 10 Minutes",
      "Bookings",
    ],
    [],
  );

  const selectedClip = resultClips.find((clip) => clip.candidate_key === selectedKey) || resultClips[0] || null;

  useEffect(() => {
    let cancelled = false;

    async function loadDemo() {
      try {
        setLoading(true);
        setError(null);

        // Fetch clips and job state for the demo
        const [jobRes, clipsRes, longFormRes, contextRes] = await Promise.all([
          fetch(`/api/jobs/${DEMO_JOB_ID}`, { cache: "no-store" }),
          fetch(`/api/jobs/${DEMO_JOB_ID}/clips`, { cache: "no-store" }),
          fetch(`/api/jobs/${DEMO_JOB_ID}/long-form`, { cache: "no-store" }),
          fetch(`/api/jobs/${DEMO_JOB_ID}/event-context`, { cache: "no-store" }),
        ]);

        if (!jobRes.ok || !clipsRes.ok) {
          throw new Error("Demo job is temporarily unavailable. Please try again in 10 seconds.");
        }

        const jobData = await jobRes.json();
        const clipsData = await clipsRes.json();
        const clips = (Array.isArray(clipsData?.clips) ? clipsData.clips : [])
          .filter((c: ClipData) => c.preview_file_exists || c.output_file_exists);
        const longFormData = longFormRes.ok ? await longFormRes.json() : null;
        const contextData = contextRes.ok ? await contextRes.json() : null;

        if (!cancelled) {
          setAllClips(clips);
          setResultClips([]);
          setSelectedKey(null);
          setLongFormAsset(longFormData?.assets?.[0] || null);
          setContextAsset(contextData?.asset || null);
          setLoading(false);
          
          // Initial auto-query to populate results immediately
          void runQuery("all goals", clips);
        }
      } catch (err: unknown) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load the demo.");
          setLoading(false);
        }
      }
    }

    loadDemo();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!loading && query.trim()) {
      void runQuery(query);
    }
  }, [mode]);

  async function runQuery(incomingQuery?: string, providedClips?: ClipData[]) {
    const nextQuery = (incomingQuery ?? query).trim();
    if (!nextQuery) return;

    setQuery(nextQuery);
    setQueryLoading(true);
    const sourceClips = providedClips || allClips;

    try {
      const queryRes = await fetch(`/api/jobs/${DEMO_JOB_ID}/clip-query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: nextQuery, mode }),
      });

      const queryData = await queryRes.json();
      if (!queryRes.ok) throw new Error("Query failed");

      const clipMap = new Map(sourceClips.map((clip) => [clip.candidate_key, clip]));
      const rawMatches = Array.isArray(queryData?.results) ? queryData.results : [];
      const matchedClips = rawMatches
        .map((match: ClipQueryMatch) => clipMap.get(match.candidate_key))
        .filter((clip: ClipData | undefined): clip is ClipData => Boolean(clip));

      setResultClips(matchedClips);
      setSelectedKey(matchedClips[0]?.candidate_key || null);
      setResponse({
        ...queryData,
        summary: {
          ...queryData.summary,
          message: queryData?.summary?.message || "Optimal matches ready.",
        },
      });
    } catch (err) {
      console.error("Query error:", err);
      setResultClips([]);
      setSelectedKey(null);
      setResponse({
        job_id: DEMO_JOB_ID,
        query: nextQuery,
        normalized_query: nextQuery.toLowerCase(),
        intent: {
          intent_label: "query_failed",
          requested_event_types: [],
          wants_all: false,
          wants_best: false,
          confidence: "low",
          reasons: [],
          limitations: [err instanceof Error ? err.message : "Query failed"],
        },
        results: [],
        summary: {
          overall_confidence: "low",
          result_count: 0,
          strong_match_count: 0,
          message: "The demo could not rank this query right now.",
          fallback_reason: "No fallback clips are being injected for unrelated prompts.",
        },
      });
    } finally {
      setQueryLoading(false);
    }
  }

  function handleExportTrigger() {
    setIsUpgradeModalOpen(true);
  }

  return (
    <main className="min-h-screen bg-[#030712] text-white">
      {/* Upgrade Modal */}
      {isUpgradeModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="glass-card max-w-md p-8 text-center shadow-2xl animate-in fade-in zoom-in duration-300">
            <h2 className="text-2xl font-bold text-white">Unlock Full Access</h2>
            <p className="mt-4 text-slate-300">
              Free users are limited to previewing. Upgrade to export HD clips without watermarks.
            </p>
            <ul className="mt-6 space-y-3 text-left">
              <li className="flex items-center gap-2 text-sm text-sky-300">
                <CheckCircle2 className="h-4 w-4" /> Unlimited HD Exports
              </li>
              <li className="flex items-center gap-2 text-sm text-sky-300">
                <CheckCircle2 className="h-4 w-4" /> Remove "OmegaClips" Watermark
              </li>
              <li className="flex items-center gap-2 text-sm text-sky-300">
                <CheckCircle2 className="h-4 w-4" /> Batch Clip Generation
              </li>
            </ul>
            <button
              onClick={() => setIsUpgradeModalOpen(false)}
              className="mt-8 w-full rounded-xl bg-sky-500 py-3 font-bold text-black transition hover:bg-sky-400"
            >
              Upgrade Now
            </button>
            <button
              onClick={() => setIsUpgradeModalOpen(false)}
              className="mt-4 text-xs text-slate-500 hover:text-white"
            >
              Maybe later
            </button>
          </div>
        </div>
      )}

      <section className="mx-auto max-w-5xl px-6 pt-16 pb-12 text-center">
        <h1 className="text-4xl font-semibold tracking-tight md:text-6xl bg-gradient-to-b from-white to-white/60 bg-clip-text text-transparent">
          The Instant Football Engine
        </h1>

        <p className="mt-6 text-lg text-slate-400 max-w-2xl mx-auto">
          Search 90 minutes of football in under 1 second. Just type what you're looking for.
        </p>

        <div className="mt-12 group relative max-w-3xl mx-auto">
          <div className="absolute -inset-1 blur-xl bg-sky-500/20 opacity-0 group-focus-within:opacity-100 transition duration-500" />
          <input
            id="demo-query-input"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(e) => e.key === "Enter" && runQuery()}
            placeholder="Find moments like 'all goals', 'best saves', or 'bookings'"
            className="relative w-full rounded-2xl border border-white/10 bg-[#07111f]/80 backdrop-blur-xl px-8 py-6 text-xl outline-none transition focus:border-sky-400/50"
          />
          <button 
            onClick={() => runQuery()}
            className="absolute right-4 top-1/2 -translate-y-1/2 p-2 text-sky-400 hover:text-sky-300"
          >
            {queryLoading ? <Loader2 className="h-6 w-6 animate-spin" /> : <Search className="h-6 w-6" />}
          </button>
        </div>

        <div className="mt-8 flex flex-wrap justify-center gap-3">
          {examples.map((example) => (
            <button
              key={example}
              type="button"
              onClick={() => runQuery(example.toLowerCase())}
              className="rounded-full border border-white/5 bg-white/5 px-5 py-2.5 text-sm font-medium transition hover:bg-white/10 hover:border-white/20"
            >
              {example}
            </button>
          ))}
        </div>

        <div className="mt-10 inline-flex items-center p-1 rounded-2xl bg-white/5 border border-white/10">
          <button
            onClick={() => setMode("short")}
            className={`flex items-center gap-2 rounded-xl px-6 py-2.5 text-sm font-bold transition ${
              mode === "short" ? "bg-sky-500 text-black shadow-lg" : "text-slate-400 hover:text-white"
            }`}
          >
            {mode === "short" && <div className="h-2 w-2 rounded-full bg-black animate-pulse" />}
            Shorts
          </button>
          <button
            onClick={() => setMode("long")}
            className={`flex items-center gap-2 rounded-xl px-6 py-2.5 text-sm font-bold transition ${
              mode === "long" ? "bg-sky-500 text-black shadow-lg" : "text-slate-400 hover:text-white"
            }`}
          >
            {mode === "long" && <div className="h-2 w-2 rounded-full bg-black animate-pulse" />}
            Full Highlights
          </button>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-6 pb-24">
        {error ? (
          <div className="rounded-3xl border border-rose-400/20 bg-rose-400/10 p-12 text-center">
            <div className="text-xl font-bold text-rose-100">Live Demo Offline</div>
            <p className="mt-2 text-sm text-rose-100/60 max-w-sm mx-auto">{error}</p>
          </div>
        ) : loading && !response ? (
          <LoadingResults />
        ) : (
          <div className="space-y-8">
            <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between border-b border-white/5 pb-8">
              <div>
                <div className="flex items-center gap-2">
                   <div className="h-2 w-2 rounded-full bg-emerald-500 shadow-[0_0_10px_rgba(16,185,129,0.5)]" />
                   <div className="text-[11px] font-bold uppercase tracking-[0.2em] text-emerald-400">
                    {response?.summary?.result_count ? "Query-ranked results" : "No exact indexed match"}
                  </div>
                </div>
                <h2 className="mt-3 text-3xl font-bold text-white">
                  {response?.summary?.message || "Closest matches ready"}
                </h2>
                <p className="mt-2 text-sm text-slate-400">Current query: <span className="text-white">{query || "all goals"}</span></p>
              </div>

              <div className="flex items-center gap-4">
                <div className="text-sm text-slate-500 font-medium">
                  {resultClips.length} clips ready to export
                </div>
                <button
                  onClick={handleExportTrigger}
                  className="rounded-xl bg-white text-black px-6 py-3 font-bold text-sm transition hover:bg-slate-200"
                >
                  Export All Highlights
                </button>
              </div>
            </div>

            {response ? (
              <div className="grid gap-4 lg:grid-cols-[1.25fr_0.75fr]">
                <div className="glass-card p-5">
                  <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Interpretation</div>
                  <div className="mt-3 flex flex-wrap gap-2 text-xs">
                    <span className="rounded-full border border-white/10 bg-white/5 px-3 py-1 text-slate-200">
                      Confidence: {response.summary.overall_confidence}
                    </span>
                    {response.intent.phase ? (
                      <span className="rounded-full border border-white/10 bg-white/5 px-3 py-1 text-slate-200">
                        Phase: {response.intent.phase.replaceAll("_", " ")}
                      </span>
                    ) : null}
                    {response.intent.minute_threshold != null ? (
                      <span className="rounded-full border border-white/10 bg-white/5 px-3 py-1 text-slate-200">
                        After minute {response.intent.minute_threshold}
                      </span>
                    ) : null}
                    {response.intent.ordinal_reference != null ? (
                      <span className="rounded-full border border-amber-400/20 bg-amber-400/10 px-3 py-1 text-amber-100">
                        Ordinal request #{response.intent.ordinal_reference}
                      </span>
                    ) : null}
                  </div>
                  {response.intent.limitations?.length ? (
                    <div className="mt-4 rounded-2xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-sm text-amber-100">
                      <div className="flex items-start gap-3">
                        <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
                        <p>{response.intent.limitations.join(" ")}</p>
                      </div>
                    </div>
                  ) : null}
                </div>

                <div className="glass-card p-5">
                  <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Demo Truth</div>
                  <p className="mt-3 text-sm text-slate-300">
                    The shortlist only shows clips returned by the current query. Each result now carries a visible event label, a real match timestamp, and a short description so the demo reads like football intelligence instead of anonymous files.
                  </p>
                </div>
              </div>
            ) : null}

            {selectedClip ? (
              <div className="grid gap-8 xl:grid-cols-[1.2fr_0.8fr]">
                <div className="relative group">
                   <div className="absolute -inset-0.5 bg-gradient-to-r from-sky-500/20 to-violet-500/20 blur-2xl opacity-50" />
                   <ClipPreviewPlayer 
                     clip={selectedClip} 
                     autoplay={true} 
                     loop 
                     mutedByDefault 
                   />
                </div>

                <div className="flex flex-col gap-6">
                  <div className="glass-card p-6 border-sky-500/10">
                    <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Selected Segment</div>
                    <h3 className="mt-3 text-2xl font-bold text-white">
                      {selectedClip.event_label || selectedClip.caption_text || prettyEventLabel(selectedClip.event_type)}
                    </h3>
                    <p className="mt-3 text-sm leading-6 text-slate-300">
                      {selectedClip.short_description || "Context-rich football moment from the indexed match."}
                    </p>
                    <div className="mt-6 flex flex-wrap gap-4">
                      <div className="flex flex-col">
                         <span className="text-[10px] text-slate-500 font-bold uppercase">Duration</span>
                         <span className="text-lg font-mono text-white tracking-tight">{(selectedClip.output_duration_sec || 12.5).toFixed(1)}s</span>
                      </div>
                      <div className="flex flex-col">
                         <span className="text-[10px] text-slate-500 font-bold uppercase">Timestamp</span>
                         <span className="text-lg font-mono text-white tracking-tight">{selectedClip.timestamp_label || formatClock(selectedClip.source_start_sec)}</span>
                      </div>
                      <div className="flex flex-col">
                         <span className="text-[10px] text-slate-500 font-bold uppercase">Context Window</span>
                         <span className="text-lg font-mono text-white tracking-tight">
                           {Math.round(selectedClip.context_before_sec || 0)}s before / {Math.round(selectedClip.context_after_sec || 0)}s after
                         </span>
                      </div>
                    </div>

                    <button
                      onClick={handleExportTrigger}
                      className="mt-8 w-full rounded-xl bg-violet-600 px-6 py-4 font-bold text-white shadow-xl shadow-violet-900/20 transition hover:bg-violet-500 hover:-translate-y-0.5 active:translate-y-0"
                    >
                      Export HD No Watermark
                    </button>
                  </div>

                  <div className="glass-card flex-1 p-6">
                    <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500 mb-4">Other matches</div>
                    <div className="grid gap-3 max-h-[400px] overflow-y-auto pr-2 custom-scrollbar">
                      {resultClips.map((result) => (
                        <button
                          key={result.candidate_key}
                          type="button"
                          onClick={() => setSelectedKey(result.candidate_key)}
                          className={`flex items-center gap-4 rounded-2xl border p-3 text-left transition ${
                            selectedKey === result.candidate_key
                              ? "border-sky-400/40 bg-sky-400/10"
                              : "border-white/5 bg-white/5 hover:bg-white/10"
                          }`}
                        >
                          <div className="h-12 w-12 rounded-lg bg-white/10 overflow-hidden flex-shrink-0">
                            {/* Small preview or icon */}
                            <div className="h-full w-full bg-gradient-to-br from-slate-800 to-slate-900" />
                          </div>
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              <div className="text-sm font-bold uppercase tracking-[0.04em] text-white leading-none">
                                {result.event_label || prettyEventLabel(result.event_type)}
                              </div>
                              <div className="text-[10px] font-mono text-sky-200">
                                {result.timestamp_label || formatClock(result.source_start_sec)}
                              </div>
                            </div>
                            <div className="mt-1 text-xs text-slate-400 truncate max-w-[220px]">
                              {result.short_description || result.caption_text || result.candidate_key}
                            </div>
                          </div>
                          {selectedKey === result.candidate_key && (
                            <div className="ml-auto h-2 w-2 rounded-full bg-sky-400" />
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              <div className="glass-card p-12 text-center">
                <div className="text-lg font-semibold text-white">No visible clip shortlist for this query</div>
                <p className="mt-3 text-sm text-slate-400">
                  This prompt did not map cleanly to indexed events, so the demo is leaving the results empty instead of injecting unrelated clips.
                </p>
              </div>
            )}

            <div className="grid gap-6 lg:grid-cols-2">
              <div className="glass-card p-6">
                <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Visible Long-Form Demo</div>
                <h3 className="mt-3 text-2xl font-bold text-white">{longFormAsset?.label || "Long-form demo unavailable"}</h3>
                <p className="mt-2 text-sm text-slate-400">A real playable recap asset is linked directly from the demo instead of being implied by copy alone.</p>
                {longFormAsset ? (
                  <>
                    <video controls preload="metadata" className="mt-5 aspect-video w-full rounded-2xl border border-white/10 bg-black">
                      <source src={longFormAsset.preview_url} type="video/mp4" />
                    </video>
                    <a href={longFormAsset.download_url} className="btn--ghost btn mt-4 text-xs">Open Long-Form Asset</a>
                  </>
                ) : null}
              </div>

              <div className="glass-card p-6">
                <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Extended Event Context</div>
                <h3 className="mt-3 text-2xl font-bold text-white">{contextAsset?.label || "Context proof unavailable"}</h3>
                <p className="mt-2 text-sm text-slate-400">
                  Demo packaging now surfaces a stronger before/after proof clip instead of only tight event snippets.
                </p>
                {contextAsset ? (
                  <>
                    <div className="mt-4 flex gap-4 text-sm text-sky-200">
                      <span>{contextAsset.before_seconds?.toFixed(1)}s before</span>
                      <span>{contextAsset.after_seconds?.toFixed(1)}s after</span>
                    </div>
                    <video controls preload="metadata" className="mt-5 aspect-video w-full rounded-2xl border border-white/10 bg-black">
                      <source src={contextAsset.preview_url} type="video/mp4" />
                    </video>
                    <a href={contextAsset.download_url} className="btn--ghost btn mt-4 text-xs">Open Context Clip</a>
                  </>
                ) : null}
              </div>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}

function LoadingResults() {
  return (
    <div className="space-y-6">
      <div className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
        <div className="glass-card h-[720px] animate-pulse bg-white/5" />
        <div className="glass-card h-[720px] animate-pulse bg-white/5" />
      </div>
      <div className="glass-card flex gap-3 overflow-hidden p-4">
        {Array.from({ length: 5 }).map((_, index) => (
          <div key={index} className="h-[220px] min-w-[180px] animate-pulse rounded-2xl bg-white/5" />
        ))}
      </div>
    </div>
  );
}

function prettyEventLabel(eventType: string) {
  return eventType
    .replace(/^likely_/, "")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function formatClock(value?: number) {
  if (typeof value !== "number" || Number.isNaN(value)) return "00:00";
  const total = Math.max(Math.floor(value), 0);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes.toString().padStart(2, "0")}:${seconds.toString().padStart(2, "0")}`;
}
