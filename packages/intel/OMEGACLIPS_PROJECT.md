# OmegaClips Project Guide

Generated: 2026-04-14

## What This Project Is

OmegaClips is a football video analysis and short-form highlight generation system.

At a high level it:

1. Ingests football match video.
2. Detects and scores interesting moments.
3. Builds crop, caption, and render plans.
4. Renders vertical short-form MP4 clips.
5. Produces publishing metadata, review artifacts, and downstream export summaries.

The main backend code lives in `football_pipeline/`. There is also a `frontend/` app for review and export surfaces.

## Main Entry Points

- `run_pipeline.py`
  Purpose: local end-to-end runner for producing real MP4 outputs from a source video.
- `football_pipeline/orchestrator.py`
  Purpose: the main orchestration layer for the football pipeline.
- `server.py`
  Purpose: local server entrypoint used by parts of the project tooling/UI flow.
- `run_review_panel.py`
  Purpose: helper script for review UI workflows.

## Primary Folders

- `football_pipeline/`
  Core backend pipeline modules.
- `frontend/`
  Frontend review/export UI.
- `input/`
  Source videos for local runs.
- `input/exports/`
  Current RG-4 render outputs for source-video-based runs.
- `workspace/`
  Per-job runtime artifacts and debug summaries.
- `output/`, `output_shorts/`
  Older or alternate output locations from earlier project phases.
- `artifacts/`
  Benchmarks, audits, reports, and experiment outputs.
- `temp_batch*/`
  Iterative batch-development and experiment snapshots.

## Core Pipeline Layout

The project is organized around staged layers:

### FI Layers

- `FI-1`
  Ball tracking and ball-context foundation.
  Main files: `ball_tracking.py`, `ball_tracking_summary.py`
- `FI-2`
  Ball-aware event and candidate confidence adjustments.
  Main files: `ball_aware_event_quality.py`, `ball_aware_candidate_confidence.py`
- `FI-3`
  Key-moment detection.
  Main files: `key_moment_detection.py`, `key_moment_summary.py`
- `FI-4`
  Attacking phase inference.
  Main files: `attacking_phase_inference.py`, `attacking_phase_summary.py`
- `FI-5`
  Decisive action inference.
  Main files: `decisive_action_inference.py`, `decisive_action_summary.py`
- `FI-6`
  Terminal outcome typing.
  Main files: `terminal_outcome_typing.py`, `terminal_outcome_summary.py`
- `FI-7`
  Broadcast payoff confirmation.
  Main files: `broadcast_payoff_confirmation.py`, `broadcast_payoff_summary.py`
- `FI-8`
  Scoreboard/broadcast state confirmation.
  Main files: `scoreboard_state_confirmation.py`, `scoreboard_state_summary.py`
- `FI-9`
  Play-state inference/support.
- `FI-10`
  Ball-tracking upgrade and downstream effects.
- `FI-11`
  Event typing support and inference.
- `FI-12`
  Highlight packaging and downstream packaging support.
- `FI-13`
  Smart crop framing and crop downstream effects.

### RG Layers

- `RG-1`
  Render composition planning.
  Main files: `render_composition.py`
- `RG-2`
  Caption generation and timing/layout.
  Main files: `caption_generation.py`
- `RG-3`
  Final render planning and export manifesting.
  Main files: `final_render_plan.py`, `final_export_manifest.py`
- `RG-4`
  Render execution, validation, and output registry.
  Main files: `render_execution.py`, `render_validation.py`, `render_output_registry.py`
- `RG-5`
  Audio, dynamic crop, and visual quality support.
  Main files: `audio_processing.py`, `dynamic_crop_engine.py`, `render_visual_enhancements.py`
- `RG-6`
  Frontend/UI review and jobs dashboard features.
  Main files live mostly in `frontend/`
- `RG-7`
  Publishing metadata, publish readiness, and delivery bundles.
  Main files: `publishing_metadata.py`, `publish_readiness.py`, `delivery_bundle.py`
- `RG-8`
  YouTube publishing, queueing, and publishing history.
  Main files: `youtube_publishing.py`, `publishing_queue.py`, `publishing_history.py`

## Important Supporting Systems

### Candidate System

These files build candidate discovery and ranking across clips and assets:

- `candidate_retrieval.py`
- `candidate_queries.py`
- `candidate_discovery.py`
- `candidate_labels.py`
- `candidate_profiles.py`
- `candidate_consolidation.py`
- `cross_asset_candidate_queries.py`
- `cross_asset_candidate_profiles.py`
- `cross_asset_candidate_ranking.py`

### Export/Reel System

- `candidate_clip_selection.py`
- `candidate_export_packaging.py`
- `candidate_reel_assembly.py`
- `candidate_reel_presentation.py`
- `candidate_reel_ranking.py`
- `final_candidate_reel_export.py`

### Review System

The project contains a large review workflow stack:

- review queue and packets
- reviewer assignment
- reviewer inbox
- review actions and persistence
- conflict logging and rollback
- execution console and receipts
- audit timeline and dashboard summaries

Most of these modules are named `review_*`, `reviewer_*`, `dashboard_*`, `ui_*`, and `api_facade_*` inside `football_pipeline/`.

## Config and IO

- `football_pipeline/config.py`
  Main configuration object used throughout the pipeline.
- `football_pipeline/io.py`
  JSON artifact writing, probing, frame sampling, and various helpers.

Two especially important config areas:

- render/export thresholds
- publishing/readiness thresholds

These have a big effect on whether a clip becomes:

- `ready_for_export`
- `ready_for_export_with_warnings`
- `blocked_from_export`
- `suppressed_from_export`

## Current Local End-to-End Flow

For a local run with:

```powershell
python run_pipeline.py input/Sporting.mp4
```

the effective runtime flow is:

1. `run_pipeline.py` builds a relaxed local `PipelineConfig`.
2. `FootballPipelineOrchestrator.run_full_pipeline()` creates a job under `workspace/`.
3. Ball tracking samples frames from the source video.
4. Synthetic packaged events are created for the local verification path.
5. Event typing, packaging, crop, composition, and caption summaries are generated.
6. RG-3 builds final render plans.
7. RG-4 renders actual MP4 files into `<source_folder>/exports`.
8. RG-7 computes publish-readiness from real render outputs.
9. A pipeline summary is written to the job folder.

## Verified Output Location

The current verified output path for source-based runs is:

- `input/exports/`

Example successfully generated files:

- `input/exports/cand_000__rp_000.mp4`
- `input/exports/cand_001__rp_001.mp4`
- `input/exports/cand_002__rp_002.mp4`

Example successful job:

- `workspace/job_34114d81/`

Useful artifacts inside that job:

- `debug/ball_tracking_summary.json`
- `debug/event_typing_summary.json`
- `debug/highlight_packaging_summary.json`
- `debug/smart_crop_framing_summary.json`
- `debug/render_composition_summary.json`
- `debug/caption_generation_summary.json`
- `debug/final_render_plan_summary.json`
- `debug/render_execution_summary.json`
- `debug/publishing_metadata_summary.json`
- `pipeline_summary.json`

## Recent Runtime Fixes

The following issues were fixed during the current debugging pass:

1. `run_full_pipeline()` existed in the file but was not actually attached to `FootballPipelineOrchestrator`.
2. The pipeline runner reported MP4s from the wrong directory.
3. Publish-readiness was using RG-3 plans instead of actual RG-4 render outputs.
4. Ball tracking was being called with a video path string instead of sampled frames.
5. Ball tracking crashed on tiny contours and non-finite contour geometry.
6. RG-4 render execution had missing local variables in the live code path.
7. Local verification runs were blocked by overly strict RG-3 export thresholds.
8. Summary reporting only counted `render_succeeded`, not `render_succeeded_with_warnings`.

## Tests

The repository includes a very large pytest suite, with test files covering:

- FI layers
- RG layers
- candidate discovery/ranking
- review workflows
- publishing and delivery
- frontend UI contracts

Representative test groups:

- `test_fi*.py`
- `test_rg*.py`
- `test_batch*.py`
- `frontend/tests/*.py`

Note:

Some local test runs in this environment hit Windows temp-directory permission issues unrelated to the pipeline logic itself.

## Existing Documentation

There are already large reference files in the repo:

- `CODEBASE.md`
- `CODEBASE_REFERENCE.md`

Those are broader generated references. This file is meant to be the practical single-file project guide.

## Recommended Starting Points

If you are trying to understand the project quickly, start here:

1. `run_pipeline.py`
2. `football_pipeline/orchestrator.py`
3. `football_pipeline/config.py`
4. `football_pipeline/final_render_plan.py`
5. `football_pipeline/render_execution.py`
6. `football_pipeline/publish_readiness.py`
7. `frontend/src/app/`

## Short Summary

OmegaClips is a large football highlight generation platform with:

- CV-based event understanding
- candidate discovery and cross-asset ranking
- render planning and actual MP4 generation
- publishing-readiness logic
- review workflows and UI surfaces

The backend center of gravity is `football_pipeline/`, and the currently verified real-output path for local runs is `input/exports/`.
