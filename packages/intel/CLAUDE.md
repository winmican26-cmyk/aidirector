# OmegaClips Claude Guide

Start by reading `OMEGACLIPS_PROJECT.md` for the project map and runtime flow.

## Scope

This workspace is the OmegaClips football analysis and highlight generation project.

- Backend pipeline code lives in `football_pipeline/`.
- Frontend review and export UI lives in `frontend/`.
- `football-app/` has its own `CLAUDE.md` and `AGENTS.md`; when working there, follow those local instructions too.

## Good Starting Points

- `run_pipeline.py`
- `football_pipeline/orchestrator.py`
- `football_pipeline/config.py`
- `football_pipeline/final_render_plan.py`
- `football_pipeline/render_execution.py`
- `frontend/src/app/`

## Working Norms

- Prefer targeted fixes over broad refactors.
- Preserve existing pipeline contracts and JSON artifact shapes unless the task explicitly requires changing them.
- Many tests are intentionally granular and stage-specific; update or add the narrowest test that proves the change.
- Treat `temp_batch*/`, `workspace/`, `output/`, and generated artifacts as runtime/debug outputs unless a task explicitly targets them.

## Validation

- For backend work, prefer focused `pytest` runs for the affected module or batch.
- For frontend work, use the commands already defined in `frontend/` and keep changes aligned with the existing app structure.
- If a change affects end-to-end render or export behavior, call that out explicitly and verify the nearest summary artifact or test.
