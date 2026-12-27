"""
Batch 103: Review Plan Execution Guardrails Tests

Tests guardrail evaluation for safe-only plans, mixed plans, manual-only plans,
missing plans, override blocking, conflict blocking, deterministic ordering,
artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_plan_execution_guardrails import evaluate_review_plan_execution_guardrails


def _make_plans(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"review_session_plans": entries, "summary_stats": {"total_plans": len(entries)}}


def _make_presets(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"session_plan_presets": entries, "summary_stats": {"total_presets": len(entries)}}


class TestBatch103ReviewPlanExecutionGuardrails:
    """Test review plan execution guardrails."""

    def test_safe_only_plan_allowed_full_execution(self):
        """Confirm plan with only safe batch actions gets allow_full_safe_execution."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_safe", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a", "b"],
            "safe_batch_action_groups": [
                {"batch_action_name": "approve_all_fast_path", "target_keys": ["a", "b"], "safe_to_execute": True},
            ],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])

        result = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, plan_id="plan_r1_safe")

        gr = result["guardrail_result"]
        assert gr["execution_decision"] == "allow_full_safe_execution"
        assert gr["safe_actions_count"] == 2
        assert gr["blocked_actions_count"] == 0

    def test_mixed_plan_allowed_partial_safe_execution(self):
        """Confirm plan with both safe and manual actions gets allow_partial_safe_execution."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_mixed", "reviewer_id": "r1", "plan_type": "mixed_priority_session",
            "plan_priority": "high", "target_reel_keys": ["a", "b", "c"],
            "safe_batch_action_groups": [
                {"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True},
            ],
            "manual_review_groups": [
                {"group_type": "manual_review", "target_keys": ["b"], "count": 1},
            ],
            "escalation_groups": [
                {"escalation_type": "conflict_resolution", "target_keys": ["c"], "count": 1},
            ],
        }])
        presets = _make_presets([])

        result = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, plan_id="plan_r1_mixed")

        gr = result["guardrail_result"]
        assert gr["execution_decision"] == "allow_partial_safe_execution"
        assert gr["safe_actions_count"] >= 1
        assert gr["manual_actions_count"] >= 1 or gr["blocked_actions_count"] >= 1

    def test_manual_only_plan_preview_only(self):
        """Confirm plan with only manual/escalation actions gets preview_only."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_manual", "reviewer_id": "r1", "plan_type": "conflict_resolution_session",
            "plan_priority": "urgent", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [],
            "manual_review_groups": [],
            "escalation_groups": [
                {"escalation_type": "conflict_resolution", "target_keys": ["a"], "count": 1},
            ],
        }])
        presets = _make_presets([])

        result = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, plan_id="plan_r1_manual")

        gr = result["guardrail_result"]
        assert gr["execution_decision"] == "preview_only"
        assert gr["safe_actions_count"] == 0

    def test_missing_plan_blocked(self):
        """Confirm missing plan_id results in blocked decision."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=True)
        plans = _make_plans([])
        presets = _make_presets([])

        result = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, plan_id="nonexistent")

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "plan_not_found"

    def test_override_action_blocked(self):
        """Confirm override actions are blocked in guardrails."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=True)
        # Preset with escalation_only mode simulates override scenario.
        plans = _make_plans([])
        presets = _make_presets([{
            "preset_id": "preset_conflicts", "preset_type": "handle_conflicts_only",
            "execution_mode": "escalation_only", "safe_to_apply_directly": False,
            "included_reel_keys": ["a"],
        }])

        result = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, preset_id="preset_conflicts")

        gr = result["guardrail_result"]
        assert gr["execution_decision"] == "preview_only"
        assert gr["blocked_actions_count"] >= 1

    def test_conflict_action_blocked(self):
        """Confirm conflict escalation actions are blocked."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_conflict", "reviewer_id": "r1", "plan_type": "conflict_resolution_session",
            "plan_priority": "urgent", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [],
            "manual_review_groups": [],
            "escalation_groups": [
                {"escalation_type": "conflict_resolution", "target_keys": ["a"], "count": 1},
            ],
        }])
        presets = _make_presets([])

        result = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, plan_id="plan_conflict")

        gr = result["guardrail_result"]
        assert gr["execution_decision"] in ("preview_only", "allow_partial_safe_execution")
        assert gr["blocked_actions_count"] >= 1 or gr["manual_actions_count"] >= 1

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same guardrail result."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_safe", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a", "b"],
            "safe_batch_action_groups": [
                {"batch_action_name": "approve_all_fast_path", "target_keys": ["a", "b"], "safe_to_execute": True},
            ],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])

        r1 = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, plan_id="plan_r1_safe")
        r2 = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, plan_id="plan_r1_safe")

        assert r1["guardrail_result"] == r2["guardrail_result"]

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_plan_execution_guardrails_summary.json written."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_safe", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [
                {"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True},
            ],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])

        result = evaluate_review_plan_execution_guardrails(plans, presets, config=cfg, plan_id="plan_r1_safe")

        from football_pipeline.io import write_review_plan_execution_guardrails_summary
        write_review_plan_execution_guardrails_summary(tmp_path / "review_plan_execution_guardrails_summary.json", result)

        data = json.loads((tmp_path / "review_plan_execution_guardrails_summary.json").read_text(encoding="utf-8"))
        assert "guardrail_result" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_plan_execution_guardrails_enabled=False)
        result = evaluate_review_plan_execution_guardrails({}, {}, config=cfg, plan_id="plan_r1_abc")

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_plan_execution_guardrails_disabled"
        assert result["guardrail_result"] is None
