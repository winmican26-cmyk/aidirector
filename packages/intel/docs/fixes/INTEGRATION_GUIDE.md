# OmegaClips - Pipeline Bug Fix: Integration Guide

## Summary of Bugs Fixed

| # | File | Line(s) | Bug | Fix |
|---|------|---------|-----|-----|
| 1 | `render_execution.py` | 74, 90 | Output path never returned to caller | `execute_render_plan()` now builds and returns `render_output_registry` |
| 2 | `orchestrator.py` | 13246, 13382 | MP4 search looks in job-local `clips/` folder, renders go to `<source>/exports/` | `search_for_rendered_clips()` reads from registry + fallback glob on the correct path |
| 3 | `orchestrator.py` | 13366 | `render_output_registry=None` and render plan passed instead of results | `_wire_render_and_publishing()` forwards actual registry to publish layer |

## Integration Notes

This file is preserved from the external patch package. The live OmegaClips
repo had newer interfaces than the guide assumed, so the fix was adapted to
the current code rather than applied literally.

Core intent from the guide:

1. The render layer must expose real output paths.
2. The orchestrator must search the actual render output location.
3. The publishing layer must consume render results, not just render plans.
