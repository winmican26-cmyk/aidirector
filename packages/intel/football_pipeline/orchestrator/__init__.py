"""Orchestrator helper pipelines.

This package coexists with the legacy module `football_pipeline/orchestrator.py`.
To preserve imports such as `from football_pipeline.orchestrator import
FootballPipelineOrchestrator`, we load and re-export the class from the legacy
module while still allowing submodule imports like
`football_pipeline.orchestrator.long_form_pipeline`.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path


_LEGACY_PATH = Path(__file__).resolve().parent.parent / "orchestrator.py"
_SPEC = importlib.util.spec_from_file_location("football_pipeline._legacy_orchestrator", _LEGACY_PATH)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError(f"Could not load legacy orchestrator module from {_LEGACY_PATH}")
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

FootballPipelineOrchestrator = _MODULE.FootballPipelineOrchestrator

__all__ = ["FootballPipelineOrchestrator"]
