# OmegaClips — Complete Codebase Reference

> **Generated:** 2026-04-12 | **145 Python files, 2.4 MB** | **272 tests passing (FI-3–FI-8)**  
> **Project:** `c:\Users\mican\Documents\OmegaClips\`  
> **Pipeline:** `football_pipeline/` | **Tests:** `test_fi*.py`

---

## Table of Contents

1. [FI-1: Ball Tracking](#fi-1-ball-tracking) — 3 files
2. [FI-2: Ball-Aware Quality](#fi-2-ball-aware-quality--confidence) — 2 files
3. [FI-3: Key Moment Detection](#fi-3-key-moment-detection) — 2 files
4. [FI-4: Attacking Phase Inference](#fi-4-attacking-phase-inference) — 2 files
5. [FI-5: Decisive Action Inference](#fi-5-decisive-action-inference) — 2 files
6. [FI-6: Terminal Outcome Typing](#fi-6-terminal-outcome-typing) — 2 files
7. [FI-7: Broadcast Payoff Confirmation](#fi-7-broadcast-payoff-confirmation) — 2 files
8. [FI-8: Scoreboard State Confirmation](#fi-8-scoreboard--broadcast-state-confirmation) — 2 files
9. [Core Infrastructure](#core-infrastructure) — config, io, models, orchestrator
10. [Full File Index](#full-file-index) — All 145 modules with sizes

---

## FI-1: Ball Tracking

### ball_tracking.py (529 lines)
> Football-native ball detection using heuristic CV signals. Detects frame-level ball candidates (circularity, area, whiteness, motion gate, field mask), links them into deterministic tracks, scores track confidence, and attaches ball-context to event windows.

**Key functions:**
- `_compute_candidate_scores()` — Score ball candidates using area, circularity, shape, whiteness, motion, field region priors
- `detect_ball_candidates()` — Detect all ball candidates per frame
- `track_ball_sequence()` — Link candidates into deterministic tracks
- `summarize_ball_tracking()` — Produce track summary with primary track confidence
- `summarize_ball_context_for_events()` — Attach ball context to event windows

```python
"""
Ball Tracking + Ball-Context Foundation — Batch FI-1
"""
from __future__ import annotations
import math
from typing import Any
import cv2
import numpy as np
from .config import PipelineConfig

def _compute_candidate_scores(
    x: float, y: float, w: float, h: float, area: float, circularity: float,
    frame: np.ndarray, prev_center: tuple[float, float] | None = None,
    frame_idx: int = 0, prev_frame: np.ndarray | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, float]:
    """Score a single candidate using heuristic priors."""
    # Area score: ball is small, peak at ~100-200 pixels
    min_a = float(config.ball_candidate_min_area)
    max_a = float(config.ball_candidate_max_area)
    ideal_area = 100.0
    if area < min_a or area > max_a:
        area_score = 0.0
    else:
        area_score = max(0.0, 1.0 - abs(area - ideal_area) / (max_a - min_a + 1))
    # Circularity score: ball is round
    circularity_score = max(0.0, min(1.0, circularity))
    # Shape score: aspect ratio close to 1.0
    ar = max(w, h) / max(min(w, h), 1.0)
    shape_score = max(0.0, 1.0 - abs(ar - 1.0) / config.ball_candidate_max_aspect_ratio_delta)
    # Whiteness score: traditional match ball is white
    whiteness_score = 0.5
    if config.ball_tracking_use_whiteness_prior and frame is not None:
        y0, y1 = max(0, int(y - h / 2)), min(frame.shape[0], int(y + h / 2))
        x0, x1 = max(0, int(x - w / 2)), min(frame.shape[1], int(x + w / 2))
        patch = frame[y0:y1, x0:x1]
        if patch.size > 0:
            mean_val = float(np.mean(patch))
            whiteness_score = max(0.0, min(1.0, (mean_val - 100) / 155.0))
    # ... (full scoring pipeline with motion gate, field mask, linear motion bonus)
```

### ball_aware_event_quality.py (302 lines)
> FI-2 enforcement layer: ball evidence adjusts event scores. If ball is missing/weak, the system loses confidence in that event.

**Key outputs:**
- `ball_support_score` — Composite of presence label (0.35), track confidence (0.25), coverage (0.20), motion intensity (0.10), direction consistency (0.10)
- `ball_adjusted_final_score` — Original score ± adjustment based on ball evidence
- `status_impact` — boosted/unchanged/ranked_lower/suppressed/already_below

### ball_aware_candidate_confidence.py (362 lines)
> FI-2 candidate-level: aggregates ball evidence across events per candidate. Strong ball support → boost; mostly missing → penalty.

---

## FI-2: Ball-Aware Quality & Confidence

*(See ball_aware_event_quality.py and ball_aware_candidate_confidence.py above — these are the FI-2 layer.)*

---

## FI-3: Key Moment Detection

### key_moment_detection.py (~620 lines)
> Answers: "Was the ball doing something important enough to look like a real key football moment?" Scores event windows using 8 heuristic signals.

**7 Positive Signals + Weights:**
| Signal | Weight | Purpose |
|--------|--------|---------|
| ball_velocity_signal | 0.15 | Ball movement magnitude in window |
| direction_change_signal | 0.10 | Meaningful direction changes |
| payoff_proximity_signal | 0.20 | Temporal proximity to payoff events |
| reaction_signal | 0.15 | Post-event reaction structure |
| replay_proximity_signal | 0.10 | Replay markers nearby |
| buildup_shape_signal | 0.10 | Buildup-like coherence |
| box_proximity_proxy_signal | 0.10 | Ball in dangerous broadcast zones |
| audio_reaction_signal | 0.10 | Audio spike confirmation |

**Penalties:** missing_ball_penalty (up to 0.20), low_support_penalty (up to 0.15)

**Labels:** strong_key_moment / moderate_key_moment / weak_key_moment / not_key_moment

### key_moment_summary.py (~456 lines)
> Candidate aggregation: `support_score = 0.40×avg + 0.30×top + 0.20×strong_ratio + 0.10×moderate_ratio`. Boost up to +0.12, penalty up to -0.18.

---

## FI-4: Attacking Phase Inference

### attacking_phase_inference.py (~720 lines)
> Answers: "Was this sequence actually part of a meaningful attacking phase?" 7 signals classify events as attack vs non-attack.

**7 Signals + Weights:**
| Signal | Weight | Purpose |
|--------|--------|---------|
| forward_progress_signal | 0.22 | Ball progressing in attacking direction |
| danger_zone_signal | 0.20 | Ball in dangerous broadcast regions |
| attack_continuity_signal | 0.16 | Continuous attack vs isolated motion |
| transition_signal | 0.12 | Sharp rise into attack (counter-attacks) |
| pressure_signal | 0.12 | Pressure near dangerous area |
| ball_control_proxy_signal | 0.10 | Ball meaningfully under play control |
| reaction_support_signal | 0.08 | Broadcast reaction supports attack |

**Labels:** clear_attacking_phase / developing_attack / transition_attack / low_danger_possession / non_attacking_or_unclear

### attacking_phase_summary.py (~458 lines)
> Candidate aggregation with confidence adjustment. Boost up to +0.12, penalty up to -0.18.

---

## FI-5: Decisive Action Inference

### decisive_action_inference.py (~710 lines)
> Answers: "Did this attacking sequence likely culminate in a meaningful final football action?"

**7 Signals + Weights:**
| Signal | Weight | Purpose |
|--------|--------|---------|
| terminal_ball_speed_signal | 0.18 | Ball acceleration in last 30% of window |
| terminal_direction_change_signal | 0.10 | Terminal directional commit |
| payoff_resolution_signal | 0.22 | Proximity to payoff events |
| danger_peak_signal | 0.18 | Ball reaches most dangerous zone late |
| reaction_confirmation_signal | 0.10 | Audio/replay confirms terminal action |
| replay_confirmation_signal | 0.10 | Replay follows shortly after |
| attack_resolution_signal | 0.12 | FI-4 + FI-5 alignment |

**3 Penalties:** missing_ball (0.22), low_attack_context (0.16), low_resolution (0.14), weak_reaction (0.12)

**Labels:** clear_decisive_action / likely_decisive_action / possible_decisive_action / attack_without_clear_resolution / non_decisive_or_unclear

### decisive_action_summary.py (~458 lines)
> Candidate aggregation: `0.35×avg + 0.30×top + 0.20×clear_ratio + 0.10×likely_ratio + 0.05×possible_ratio`. Boost +0.14, penalty -0.20.

---

## FI-6: Terminal Outcome Typing

### terminal_outcome_typing.py (~580 lines)
> Answers: "What kind of likely football ending happened here?" First typed football-outcome layer.

**7 Signals + Weights:**
| Signal | Weight | Purpose |
|--------|--------|---------|
| terminal_speed_commit_signal | — | Strong terminal acceleration |
| terminal_direction_commit_signal | — | Coherent end-direction |
| box_entry_or_danger_peak_signal | — | Terminal phase in dangerous zone |
| delivery_shape_signal | — | Movement like delivery/final-ball |
| terminal_reaction_confirmation_signal | — | Audio/replay confirms terminal action |
| scramble_resolution_signal | — | Messy but real box resolution |
| attack_to_resolution_alignment_signal | — | FI-5 + FI-6 alignment |

**6 Labels:** likely_shot_like_action / likely_cross_like_delivery / likely_cutback_or_final_pass / likely_scramble_or_loose_box_resolution / likely_clearance_or_deflection / unresolved_or_ambiguous

**4 Penalties:** missing_ball (0.22), low_attack_context (0.18), low_resolution (0.14), chaotic_non_terminal (0.12)

### terminal_outcome_summary.py (~220 lines)
> Candidate aggregation with 3 hard rules: (1) >50% clearance/unresolved → extra penalty, (2) strong positive outcomes + consistency → strong boost, (3) strong attack but mostly unresolved → demote.

---

## FI-7: Broadcast Payoff Confirmation

### broadcast_payoff_confirmation.py (~420 lines)
> Answers: "Was this terminal football action followed by enough broadcast-style payoff confirmation?"

**7 Signals + Weights:**
| Signal | Weight | Purpose |
|--------|--------|---------|
| post_event_reaction_signal | 0.22 | Meaningful reaction after terminal action |
| replay_followthrough_signal | 0.18 | Replay behavior follows moment |
| aftermath_linger_signal | 0.14 | Post-event sequence "lingers" |
| terminal_to_payoff_alignment_signal | 0.16 | FI-6 + FI-5 align with payoff |
| danger_aftermath_confirmation_signal | 0.12 | Dangerous events get proportional confirmation |
| audio_shape_confirmation_signal | 0.08 | Post-event audio looks like real payoff |
| aftermath_consistency_signal | 0.10 | Multiple sources agree |

**4 Penalties:** no_reaction (0.18), no_replay (0.14×multiplier), weak_terminal_outcome (0.20), abrupt_reset (0.12)

**5 Labels:** strong_broadcast_payoff_confirmation / moderate / weak / possible_hidden_payoff_without_clear_broadcast_support / no_meaningful_broadcast_confirmation

### broadcast_payoff_summary.py (~210 lines)
> Candidate aggregation with 4 hard rules. Boost +0.14, penalty -0.20.

---

## FI-8: Scoreboard / Broadcast State Confirmation

### scoreboard_state_confirmation.py (~380 lines)
> Answers: "Did this event receive meaningful support from scoreboard and broadcast-state cues?"

**7 Signals + Weights:**
| Signal | Weight | Purpose |
|--------|--------|---------|
| scoreboard_visibility_signal | 0.18 | Scoreboard presence ratio around event |
| scoreboard_stability_signal | 0.14 | Consistent overlay, no flicker |
| scoreboard_change_proxy_signal | 0.16 | State shift consistent with meaningful event |
| game_phase_context_signal | 0.10 | Late-game timing proxy |
| replay_state_alignment_signal | 0.14 | Replay aligns with state changes |
| terminal_state_alignment_signal | 0.14 | FI-6/FI-7 supported by state confirmation |
| aftermath_state_consistency_signal | 0.14 | Post-event state remains coherent |

**4 Penalties:** scoreboard_missing (0.16), unstable_state (0.12), weak_terminal_alignment (0.18), false_confirmation (0.14)

**5 Labels:** strong_scoreboard_or_broadcast_state_confirmation / moderate / weak / possible_real_moment_without_clear_scoreboard_support / no_meaningful_scoreboard_or_broadcast_state_confirmation

### scoreboard_state_summary.py (~210 lines)
> Candidate aggregation with 4 hard rules. Boost +0.14, penalty -0.20. HR4 protects hidden real moments (moderated penalty only).

---

## Core Infrastructure

### config.py
> Central `PipelineConfig` dataclass with 200+ fields. Validates all thresholds, weights, penalties, booleans. Includes FI-3 through FI-8 configuration.

**Key sections:**
- IO paths, video sampling, output policy
- Goal scoring, scoreboard OCR, audio, reframing
- Ball tracking (FI-1), ball-aware quality (FI-2)
- Key moment detection (FI-3): 8 weights, 2 penalties, 3 thresholds
- Attacking phase (FI-4): 7 weights, 3 penalties, 4 thresholds
- Decisive action (FI-5): 7 weights, 3 penalties, 4 thresholds
- Terminal outcome (FI-6): 6 labels, 4 penalties, 3 thresholds
- Broadcast payoff (FI-7): 7 weights, 4 penalties, 3 thresholds
- Scoreboard state (FI-8): 7 weights, 4 penalties, 3 thresholds

### io.py
> JSON writers, job directory creation, upload handling, CSV/JSON export.

### models.py
> Data models: TrackPoint, ScoreboardState, CandidateProfile, etc.

### orchestrator.py (~12,000 lines)
> Main pipeline orchestration. Wires all FI-1 through FI-8 layers in correct order:
```
Event generation → FI-1 → FI-1 context → FI-2 quality
→ FI-3 key moment → FI-4 attacking phase → FI-5 decisive action
→ FI-6 terminal outcome → FI-7 broadcast payoff → FI-8 scoreboard state
→ quality refinement → FI-2 candidate confidence
→ FI-3/FI-4/FI-5/FI-6/FI-7/FI-8 candidate support
→ ranking → export
```

---

## Full File Index

| File | KB | Purpose |
|------|-----|---------|
| **Core (4 files)** |||
| `config.py` | 65 | Pipeline configuration + validation |
| `io.py` | 35 | JSON writers, job dirs, file I/O |
| `models.py` | 8 | Data models |
| `orchestrator.py` | 450 | Main pipeline orchestration |
| **FI Layers (16 files)** |||
| `ball_tracking.py` | 18 | FI-1: Ball candidate detection + tracking |
| `ball_aware_event_quality.py` | 11 | FI-2: Ball truth adjusts event scores |
| `ball_aware_candidate_confidence.py` | 13 | FI-2: Ball truth adjusts candidate confidence |
| `key_moment_detection.py` | 35 | FI-3: 8-signal key moment scoring |
| `key_moment_summary.py` | 18 | FI-3: Candidate aggregation |
| `attacking_phase_inference.py` | 30 | FI-4: 7-signal attack classification |
| `attacking_phase_summary.py` | 18 | FI-4: Candidate aggregation |
| `decisive_action_inference.py` | 35 | FI-5: 7-signal final-action likelihood |
| `decisive_action_summary.py` | 18 | FI-5: Candidate aggregation |
| `terminal_outcome_typing.py` | 28 | FI-6: 6-label outcome typing |
| `terminal_outcome_summary.py` | 10 | FI-6: Candidate aggregation + hard rules |
| `broadcast_payoff_confirmation.py` | 18 | FI-7: 7-signal post-event confirmation |
| `broadcast_payoff_summary.py` | 10 | FI-7: Candidate aggregation + hard rules |
| `scoreboard_state_confirmation.py` | 16 | FI-8: 7-signal broadcast-state confirmation |
| `scoreboard_state_summary.py` | 10 | FI-8: Candidate aggregation + hard rules |
| `ball_tracking_summary.py` | 6 | Ball tracking summary writer |
| **Scoreboard & OCR (4 files)** |||
| `scoreboard.py` | 75 | Core OCR scoreboard reader |
| `score_ocr.py` | 15 | OCR scoring utilities |
| `scoreboard_parser.py` | 12 | Score parsing and validation |
| `roi_calibration.py` | 10 | ROI calibration from video |
| **Event Pipeline (12 files)** |||
| `goal_windows.py` | 20 | Candidate window generation |
| `window_ranking.py` | 15 | Multi-signal window ranking |
| `action_tightening.py` | 12 | Action window tightening |
| `micro_localization.py` | 12 | Exact action moment localization |
| `reaction_refinement.py` | 10 | Celebration/aftermath refinement |
| `replay_clustering.py` | 15 | Replay detection and clustering |
| `non_goal_events.py` | 15 | Non-goal event detection |
| `non_goal_micro_localization.py` | 10 | Non-goal localization |
| `non_goal_ranking.py` | 10 | Non-goal ranking |
| `event_quality_refinement.py` | 12 | Event quality refinement |
| `event_sequences.py` | 15 | Event sequence assembly |
| `events.py` | 8 | Base event classes |
| **Candidate Pipeline (14 files)** |||
| `candidate_retrieval.py` | 15 | Cross-asset candidate retrieval |
| `candidate_profiles.py` | 12 | Candidate profile building |
| `candidate_consolidation.py` | 10 | Candidate merging |
| `candidate_confidence_refinement.py` | 10 | Confidence refinement |
| `candidate_clip_selection.py` | 12 | Clip selection per candidate |
| `candidate_labels.py` | 8 | Candidate labeling |
| `candidate_queries.py` | 10 | Candidate query system |
| `candidate_label_queries.py` | 8 | Label-based queries |
| `candidate_reel_assembly.py` | 15 | Reel assembly |
| `candidate_reel_presentation.py` | 10 | Reel presentation overlays |
| `candidate_reel_ranking.py` | 10 | Reel ranking |
| `candidate_export_packaging.py` | 10 | Export packaging |
| `cross_asset_candidate_profiles.py` | 12 | Cross-asset profiles |
| `cross_asset_candidate_ranking.py` | 10 | Cross-asset ranking |
| **Build-Up & Dribble (4 files)** |||
| `build_up_events.py` | 12 | Build-up play detection |
| `dribble_events.py` | 12 | Dribble event detection |
| `dribble_sequences.py` | 10 | Dribble sequence assembly |
| `dribble_sequence_ranking.py` | 8 | Sequence ranking |
| **Actor & Jersey (4 files)** |||
| `actor_tracks.py` | 10 | Actor tracking |
| `actor_linking.py` | 8 | Actor linking across frames |
| `jersey_cues.py` | 8 | Jersey number extraction |
| `roster_context.py` | 8 | Roster context building |
| **Review System (30+ files)** |||
| `review_queue.py` | 12 | Review queue generation |
| `review_actions.py` | 10 | Review action processing |
| `review_session_actions.py` | 12 | Session batch operations |
| `review_session_history.py` | 10 | History and rollback |
| `review_assignment.py` | 10 | Reviewer assignment |
| `reviewer_inbox.py` | 8 | Personalized worklists |
| `review_annotations.py` | 8 | Structured annotations |
| `review_evidence_cards.py` | 8 | Evidence cards |
| `review_override_suggestions.py` | 8 | Override suggestions |
| `review_smart_filters.py` | 8 | Smart filters |
| `review_concurrency.py` | 6 | Concurrency control |
| `review_identity.py` | 4 | Reviewer identity |
| `review_state_diff.py` | 6 | State diff computation |
| `review_plan_builder.py` | 8 | Session plan builder |
| `review_plan_execution.py` | 8 | Plan execution |
| `review_execution_console.py` | 8 | Execution console |
| `review_execution_receipts.py` | 6 | Execution receipts |
| `review_execution_history.py` | 6 | Execution history |
| `review_conflict_log.py` | 6 | Conflict logging |
| `review_outcome_tracking.py` | 6 | Outcome tracking |
| *(+ 10 more review modules)* | ~60 | Various review utilities |
| **Export Pipeline (8 files)** |||
| `export.py` | 10 | Export with sidecar metadata |
| `export_diversity.py` | 8 | Diversity selection |
| `export_priority_tags.py` | 6 | Priority tagging |
| `export_review_page.py` | 8 | Review page generation |
| `final_candidate_reel_export.py` | 10 | Final reel export |
| `final_decision_audit.py` | 8 | Decision audit |
| `final_review_surface.py` | 6 | Review surface |
| `final_sequence_ranking.py` | 8 | Sequence ranking |
| **UI/API Contracts (7 files)** |||
| `ui_view_models.py` | 8 | UI view models |
| `ui_action_contract.py` | 6 | Action contracts |
| `ui_action_payloads.py` | 6 | Action payloads |
| `ui_action_responses.py` | 6 | Action responses |
| `ui_binding_contract.py` | 6 | Binding contracts |
| `api_facade_handlers.py` | 8 | API handlers |
| `api_facade_spec.py` | 8 | API specification |
| **Audio & Video (6 files)** |||
| `audio.py` | 6 | Audio analysis utilities |
| `smart_crop.py` | 10 | 16:9→9:16 motion-based crop |
| `reframing.py` | 8 | Video reframing |
| `caption_presets.py` | 6 | Caption style presets |
| `caption_copy.py` | 8 | Caption text generation |
| `caption_render.py` | 8 | Caption rendering |
| **Utilities (20+ files)** |||
| `tracking.py` | 6 | General tracking |
| `pitch.py` | 6 | Pitch coordinate helpers |
| `digit_recognizer.py` | 6 | Digit recognition |
| `benchmark.py` | 8 | Benchmark test suite |
| `input_validation.py` | 6 | Input validation |
| `highlight_recovery.py` | 6 | Highlight recovery |
| `confidence_tiering.py` | 6 | Confidence tiering |
| `sequence_merge.py` | 6 | Sequence merging |
| *(+ 12 more utility modules)* | ~60 | Various helpers |

---

## Test Coverage

| Test Suite | Tests | Coverage |
|------------|-------|----------|
| `test_fi3_key_moment_detection.py` | 20 | Event-level key moment detection |
| `test_fi3_candidate_key_moment_support.py` | 14 | Candidate aggregation |
| `test_fi3_key_moment_downstream_effects.py` | 12 | Downstream proof |
| `test_fi4_attacking_phase_inference.py` | 20 | Event-level attack classification |
| `test_fi4_candidate_attacking_support.py` | 14 | Candidate aggregation |
| `test_fi4_attacking_phase_downstream_effects.py` | 12 | Downstream proof |
| `test_fi5_decisive_action_inference.py` | 20 | Event-level decisive action |
| `test_fi5_candidate_decisive_support.py` | 14 | Candidate aggregation |
| `test_fi5_decisive_action_downstream_effects.py` | 12 | Downstream proof |
| `test_fi6_terminal_outcome_typing.py` | 20 | Event-level outcome typing |
| `test_fi6_candidate_terminal_outcome_support.py` | 14 | Candidate aggregation |
| `test_fi6_terminal_outcome_downstream_effects.py` | 12 | Downstream proof |
| `test_fi7_broadcast_payoff_confirmation.py` | 20 | Event-level broadcast confirmation |
| `test_fi7_candidate_broadcast_payoff_support.py` | 14 | Candidate aggregation |
| `test_fi7_broadcast_payoff_downstream_effects.py` | 12 | Downstream proof |
| `test_fi8_scoreboard_state_confirmation.py` | 20 | Event-level state confirmation |
| `test_fi8_candidate_scoreboard_support.py` | 14 | Candidate aggregation |
| `test_fi8_scoreboard_downstream_effects.py` | 12 | Downstream proof |
| **Total** | **272** | **All passing** |

---

## Pipeline Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                     Flask Server (:8585)                      │
└──────────────────────┬───────────────────────────────────────┘
                       │
┌──────────────────────▼───────────────────────────────────────┐
│                  Orchestrator                                 │
│  ┌────────────────────────────────────────────────────────┐  │
│  │ Asset Intake → OCR → Scoreboard Validation             │  │
│  └────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │ FI-1: Ball Tracking → FI-2: Ball-Aware Quality         │  │
│  └────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │ FI-3: Key Moment Detection                             │  │
│  │ FI-4: Attacking Phase Inference                        │  │
│  │ FI-5: Decisive Action Inference                        │  │
│  │ FI-6: Terminal Outcome Typing                          │  │
│  │ FI-7: Broadcast Payoff Confirmation                    │  │
│  │ FI-8: Scoreboard State Confirmation                    │  │
│  └────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │ Event Quality Refinement → Candidate Confidence        │  │
│  │ FI-2/FI-3/FI-4/FI-5/FI-6/FI-7/FI-8 Candidate Support  │  │
│  └────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │ Ranking → Export → Review → Final Output               │  │
│  └────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────┘
```

---

## Honest Limits

The entire FI stack (FI-1 through FI-8) is:
- **Deterministic** — no randomness, no ML, no external APIs
- **Heuristic** — uses broadcast-space proxies, not true pitch mapping
- **Explainable** — every score has explicit signal breakdowns
- **Pre-semantic** — does not claim goal detection, xG, pass recognition, or tactical understanding
- **Testable** — 272 deterministic tests prove correctness and downstream effects
