'use client';

import { AlertCircle, Download, Film, Loader2, Play, Save, Search, Sparkles, ChevronRight, Zap, ArrowRight, Lock } from 'lucide-react';

import type { ClipData, ClipQueryResponse } from '@/lib/types';
import Link from 'next/link';

interface ClipQueryPanelProps {
  query: string;
  loading: boolean;
  response: ClipQueryResponse | null;
  resultClips: ClipData[];
  queryMode: 'short' | 'long';
  onQueryChange: (value: string) => void;
  onQueryModeChange: (mode: 'short' | 'long') => void;
  onSubmit: () => void;
  onUseExample: (value: string) => void;
  onSelectClip: (candidateKey: string) => void;
  onGenerateLongForm?: (query: string, variant: 'narrative_balanced' | 'high_impact') => void;
  onExportSelected?: (candidateKeys: string[]) => void;
  onSavePlaylist?: (candidateKeys: string[]) => void;
}

export default function ClipQueryPanel({
  query,
  loading,
  response,
  resultClips,
  queryMode,
  onQueryChange,
  onQueryModeChange,
  onSubmit,
  onUseExample,
  onSelectClip,
  onGenerateLongForm,
  onExportSelected,
  onSavePlaylist,
}: ClipQueryPanelProps) {
  const intentType = response?.intent?.intent_type || 'retrieval';
  const suggestedActions = response?.suggested_actions || [];
  const honestMessage = response?.honest_message;

  // Determine which result mode to show
  const showResults = intentType === 'retrieval' && response && response.results.length > 0;
  const showActions = suggestedActions.length > 0 && (intentType === 'long_form_request' || intentType === 'retrieval');
  const showFallback = intentType === 'unsupported' || (response && response.results.length === 0);

  const selectedClips = response?.results.map(r => r.candidate_key) || [];

  return (
    <div className="glass-card p-5 space-y-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.15em] text-[#a0a0b8]">
            <Sparkles className="w-4 h-4 text-sky-300" />
            Query Clips
          </div>
          <p className="mt-2 text-sm text-[#7b93ad]">
            Ask for indexed clips or request highlight generation. Results stay grounded in current event labels, captions, and review artifacts.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {/* RG-Q3 Mode Toggle */}
          <div className="flex p-1 bg-[#07111f] rounded-xl border border-[#ffffff]/[0.08]">
            <button
              onClick={() => onQueryModeChange('short')}
              className={`px-4 py-2 text-[11px] font-bold uppercase tracking-wider rounded-lg transition-all ${queryMode === 'short' ? 'bg-sky-500 text-white shadow-lg' : 'text-[#5a5a72] hover:text-white'}`}
            >
              Short
            </button>
            <button
              onClick={() => onQueryModeChange('long')}
              className={`px-4 py-2 text-[11px] font-bold uppercase tracking-wider rounded-lg transition-all ${queryMode === 'long' ? 'bg-purple-500 text-white shadow-lg' : 'text-[#5a5a72] hover:text-white'}`}
            >
              Long-Form
            </button>
          </div>
        </div>
      </div>

      <div className="flex flex-col gap-3 lg:flex-row">
        <div className="relative flex-1">
          <Search className="absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-[#3a3a4e]" />
          <input
            type="text"
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                onSubmit();
              }
            }}
            placeholder="Tell OmegaClips what you want..."
            className="w-full bg-[#030712]/60 border border-[#ffffff]/[0.08] text-white text-lg rounded-2xl pl-12 pr-4 py-5 focus:outline-none focus:border-sky-500/50 focus:ring-1 focus:ring-sky-500/50 transition-all placeholder:text-[#3a3a4e]"
          />
        </div>
        <button onClick={onSubmit} disabled={!query.trim() || loading} className="btn--primary btn min-w-[180px] text-base py-5 h-auto">
          {loading ? (
            <>
              <Loader2 className="w-5 h-5 animate-spin" />
              Processing...
            </>
          ) : (
            <>
              <Search className="w-5 h-5" />
              Generate
            </>
          )}
        </button>
      </div>

      {/* RG-Q4 Dynamic Suggestion Chips */}
      {(!response || loading) && (
        <div className="flex flex-wrap items-center gap-2 pt-2">
          <span className="text-[10px] uppercase tracking-widest text-[#5a5a72] mr-2">Try:</span>
          {(response?.suggestion_chips || ['all goals', 'big chances', '10 min recap', 'dribbles']).map((example: string) => (
            <button
              key={example}
              onClick={() => onUseExample(example)}
              className="rounded-full border border-[#ffffff]/[0.08] bg-[#07111f]/60 px-3 py-1.5 text-xs text-[#c2d3e6] transition hover:border-sky-400/30 hover:bg-sky-400/10 hover:text-white"
            >
              {example}
            </button>
          ))}
        </div>
      )}

      {response ? (
        <div className="space-y-4 rounded-2xl border border-[#ffffff]/[0.06] bg-[#07111f]/60 p-4">
          {/* Interpretation section - always shown */}
          <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
            <div className="space-y-2">
              <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">Interpretation</div>
              <div className="flex flex-wrap gap-2">
                <span className={`badge ${intentType === 'long_form_request' ? 'bg-purple-500/20 text-purple-100 border-purple-400/30' :
                    intentType === 'unsupported' ? 'bg-amber-500/20 text-amber-100 border-amber-400/30' :
                      'badge'
                  }`}>
                  Mode: {intentType.replaceAll('_', ' ')}
                </span>
                <span className={`badge ${response.summary.overall_confidence === 'high' ? 'text-emerald-400 border-emerald-400/30' :
                    response.summary.overall_confidence === 'medium' ? 'text-amber-400 border-amber-400/30' : 'text-red-400 border-red-400/30'}`}>
                  Confidence: {response.summary.overall_confidence}
                </span>
                {response.intent.phase ? <span className="badge">Phase: {response.intent.phase.replaceAll('_', ' ')}</span> : null}
                {response.intent.minute_threshold != null ? <span className="badge">After minute {response.intent.minute_threshold}</span> : null}
                {response.intent.ordinal_reference != null ? <span className="badge">Reference #{response.intent.ordinal_reference}</span> : null}
              </div>
              <p className="text-sm text-[#d9e6f2]">{response.summary.message}</p>
            </div>
            <div className={`rounded-2xl border px-3 py-2 text-sm ${response.summary.overall_confidence === 'high'
                ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-100'
                : response.summary.overall_confidence === 'medium'
                  ? 'border-amber-400/20 bg-amber-400/10 text-amber-100'
                  : 'border-red-400/20 bg-red-400/10 text-red-100'
              }`}>
              {response.summary.result_count} result{response.summary.result_count === 1 ? '' : 's'}
            </div>
          </div>

          {/* MONEY FEATURE: Generate from Query Bridge + Upgrade Prompts */}
          {(intentType === 'long_form_request' || response.intent.generation_enabled) && (
            <div className="pt-2">
              {response.intent.upgrade_prompt_reason ? (
                <div className="rounded-2xl border border-sky-500/30 bg-sky-500/10 p-5 space-y-4">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-full bg-sky-500/20 flex items-center justify-center text-sky-400">
                      <Lock className="w-5 h-5" />
                    </div>
                    <div>
                      <h4 className="text-white font-bold">Generation Requires Premium</h4>
                      <p className="text-sm text-sky-200/80">
                        {response.intent.upgrade_prompt_reason === 'insufficient_credits' 
                          ? 'You need more credits to generate this highlight.'
                          : 'Long-form generation requires a Creator plan or higher.'}
                      </p>
                    </div>
                  </div>
                  <Link href="/billing" className="btn bg-sky-500 hover:bg-sky-400 text-white w-full border-none justify-center">
                    Upgrade to Generate
                    <ArrowRight className="w-4 h-4 ml-2" />
                  </Link>
                </div>
              ) : (
                <button 
                  onClick={() => onGenerateLongForm?.(query, 'narrative_balanced')}
                  className="btn w-full bg-gradient-to-r from-purple-600 to-sky-600 hover:from-purple-500 hover:to-sky-500 border-none shadow-[0_0_20px_rgba(147,51,234,0.3)] group py-4"
                >
                  <div className="flex items-center justify-center gap-2">
                    <Film className="w-5 h-5 text-white group-hover:scale-110 transition-transform" />
                    <span className="font-bold text-white tracking-wide">Generate Highlight From This Query</span>
                  </div>
                </button>
              )}
            </div>
          )}

          {/* Confidence Gating UI */}
          {response.summary.overall_confidence === 'low' ? (
            <div className="rounded-2xl border border-amber-400/20 bg-amber-400/10 px-4 py-3 text-sm text-amber-100">
              We couldn't find exact matches for this request. Showing the closest indexed moments instead.
            </div>
          ) : (
            <>
              {/* Honest fallback message - shown when unsupported or medium confidence */}
              {(honestMessage || response.summary.overall_confidence === 'medium') && (
                <div className={`rounded-2xl border px-4 py-4 ${response.summary.overall_confidence === 'medium' ? 'border-amber-400/20 bg-amber-400/10' : 'border-amber-400/30 bg-amber-500/15'}`}>
                  <div className="flex items-start gap-3">
                    <AlertCircle className={`w-5 h-5 flex-shrink-0 mt-0.5 ${response.summary.overall_confidence === 'medium' ? 'text-amber-400' : 'text-amber-300'}`} />
                    <div className="space-y-1">
                      <p className={`text-sm ${response.summary.overall_confidence === 'medium' ? 'text-amber-100/90' : 'text-amber-100'}`}>
                        {response.summary.overall_confidence === 'medium' 
                          ? "Results shown with medium confidence. Interpretation might be slightly off."
                          : honestMessage}
                      </p>
                      <p className="text-[11px] text-amber-200/40 uppercase tracking-widest font-bold">Trust Safety Protocol Enabled</p>
                    </div>
                  </div>
                </div>
              )}

              {/* Reason badges & Expansion terms */}
              <div className="grid md:grid-cols-2 gap-4">
                {response.intent.reasons.length > 0 ? (
                  <div>
                    <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72] mb-2">Interpretation Drivers</div>
                    <div className="flex flex-wrap gap-2">
                      {response.intent.reasons.map((reason) => (
                        <span key={reason} className="rounded-full border border-sky-400/10 bg-sky-400/5 px-3 py-1 text-[11px] text-sky-200/70">
                          {reason}
                        </span>
                      ))}
                    </div>
                  </div>
                ) : null}

                {response.intent.expanded_terms && response.intent.expanded_terms.length > 0 ? (
                  <div>
                    <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72] mb-2">Query Expansion</div>
                    <div className="flex flex-wrap gap-2">
                      {response.intent.expanded_terms.map((term: string) => (
                        <span key={term} className="rounded-full border border-purple-400/20 bg-purple-400/10 px-3 py-1 text-[11px] text-purple-200/80">
                          {term.replace(/_/g, ' ')}
                        </span>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>

              {/* Limitations warning */}
              {response.intent.limitations.length > 0 ? (
                <div className="rounded-2xl border border-[#ffffff]/[0.04] bg-[#ffffff]/[0.02] px-4 py-3 text-sm text-[#7b93ad]">
                  <span className="font-bold text-[#5a5a72] mr-2">CONTEXT:</span>
                  {response.intent.limitations.join(' ')}
                </div>
              ) : null}

              {/* MODE A: RESULTS - Clip results */}
              {showResults && (
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">
                      Indexed Event Matches ({response.summary.result_count})
                    </div>
                  </div>
                  <div className="grid gap-3">
                    {response.results.map((result) => {
                      const clip = resultClips.find((item) => item.candidate_key === result.candidate_key);
                      return (
                        <button
                          key={result.candidate_key}
                          onClick={() => onSelectClip(result.candidate_key)}
                          className="rounded-2xl border border-[#ffffff]/[0.06] bg-[#030712]/70 px-4 py-3 text-left transition hover:border-sky-400/25 group"
                        >
                          <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                            <div className="space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="text-sm font-semibold text-white group-hover:text-sky-300 transition-colors">{result.candidate_key}</span>
                                <span className={`text-[10px] px-1.5 py-0.5 rounded border ${
                                  result.confidence === 'high' ? 'text-emerald-400 border-emerald-400/20 bg-emerald-400/5' :
                                  result.confidence === 'medium' ? 'text-amber-400 border-amber-400/20 bg-amber-400/5' :
                                  'text-red-400 border-red-400/20 bg-red-400/5'
                                }`}>{result.confidence} match</span>
                                {clip?.caption_text ? <span className="badge">Preview ready</span> : null}
                              </div>
                              <p className="text-sm text-[#9fb4ca]">
                                {clip?.caption_text || result.event_label || 'Indexed clip result'}
                              </p>
                              <p className="text-xs text-[#6c8197] flex items-center gap-2">
                                <span>Score {result.score.toFixed(2)}</span>
                                {result.source_start_sec != null ? (
                                  <>
                                    <span className="w-1 h-1 rounded-full bg-[#3a3a4e]" />
                                    <span>{formatSeconds(result.source_start_sec)}</span>
                                  </>
                                ) : ''}
                              </p>
                            </div>
                            <div className="text-xs text-[#6c8197] lg:max-w-[420px] bg-[#ffffff]/[0.02] rounded-lg p-2 italic leading-relaxed">
                              {result.match_reasons.join(' ')}
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* MODE B: ACTIONS - Action buttons */}
              {showActions && suggestedActions.filter(a => a.enabled).length > 0 && (
                <div className="space-y-3">
                  <div className="text-[11px] uppercase tracking-[0.15em] text-[#5a5a72]">
                    Smart Actions (based on query intent)
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {suggestedActions.filter(a => a.enabled).map((action, idx) => {
                      const Icon = getActionIcon(action.action_type);
                      return (
                        <button
                          key={idx}
                          onClick={() => handleActionClick(action, selectedClips, onGenerateLongForm, onExportSelected, onSavePlaylist, query)}
                          disabled={!action.enabled}
                          className={`rounded-2xl border px-4 py-4 text-left transition ${action.enabled
                              ? 'border-sky-400/20 bg-sky-400/5 hover:border-sky-400/40 hover:bg-sky-400/10'
                              : 'border-gray-400/20 bg-gray-400/5 opacity-60 cursor-not-allowed'
                            }`}
                        >
                          <div className="flex items-center gap-3">
                            <div className="w-10 h-10 rounded-xl bg-sky-400/10 flex items-center justify-center">
                              <Icon className="w-5 h-5 text-sky-400" />
                            </div>
                            <div>
                              <div className="text-sm font-semibold text-white">{action.label}</div>
                              <div className="text-xs text-[#7b93ad] line-clamp-1">{action.description}</div>
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* MODE C: FALLBACK - No results / unsupported */}
              {showFallback && !showActions && (
                <div className="rounded-2xl border border-red-400/15 bg-red-400/10 px-6 py-8 text-center space-y-4">
                  <div className="mx-auto w-12 h-12 rounded-full bg-red-400/10 flex items-center justify-center text-red-400">
                    <AlertCircle className="w-6 h-6" />
                  </div>
                  <p className="text-sm text-red-200 opacity-90 max-w-sm mx-auto">
                    {response.summary.fallback_reason || honestMessage || 'No strong indexed clips matched this request yet.'}
                  </p>
                  
                  {response.suggestion_chips && response.suggestion_chips.length > 0 && (
                    <div className="pt-4 border-t border-red-400/10 flex flex-wrap justify-center gap-2">
                      {response.suggestion_chips.map((suggestion: string) => (
                        <button
                          key={suggestion}
                          onClick={() => onUseExample(suggestion)}
                          className="px-3 py-1.5 rounded-full bg-[#030712]/50 border border-[#ffffff]/10 text-xs hover:bg-sky-500/20 hover:text-sky-300 transition-colors"
                        >
                          {suggestion}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}

        </div>
      ) : null}
    </div>
  );
}

function getActionIcon(actionType: string) {
  switch (actionType) {
    case 'generate_long_form':
    case 'generate_long_form_high_impact':
      return Film;
    case 'export_selected':
      return Download;
    case 'save_as_playlist':
      return Save;
    case 'retrieve_clips':
      return Search;
    default:
      return Play;
  }
}

function handleActionClick(
  action: any,
  selectedClips: string[],
  onGenerateLongForm?: (query: string, variant: 'narrative_balanced' | 'high_impact') => void,
  onExportSelected?: (candidateKeys: string[]) => void,
  onSavePlaylist?: (candidateKeys: string[]) => void,
  query?: string,
) {
  switch (action.action_type) {
    case 'generate_long_form':
    case 'generate_long_form_high_impact':
      if (onGenerateLongForm && query) {
        const variant = action.action_type === 'generate_long_form_high_impact' ? 'high_impact' : 'narrative_balanced';
        onGenerateLongForm(query, variant);
      }
      break;
    case 'export_selected':
      if (onExportSelected && selectedClips.length > 0) {
        onExportSelected(selectedClips);
      }
      break;
    case 'save_as_playlist':
      if (onSavePlaylist && selectedClips.length > 0) {
        onSavePlaylist(selectedClips);
      }
      break;
    default:
      console.log('Action not yet implemented:', action.action_type);
  }
}

function formatSeconds(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds));
  const mins = Math.floor(whole / 60);
  const secs = whole % 60;
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}
