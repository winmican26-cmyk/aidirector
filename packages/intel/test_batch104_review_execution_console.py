"""
Batch 104: Review Execution Console Tests

Tests console generation for safe-only and mixed plans, checklist generation,
deterministic ordering, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_execution_console import build_review_execution_console


def _make_dry_run(planned_actions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "dry_run_preview": {
            "target_plan_id": planned_actions[0].get("plan_id") if planned_actions else None,
            "execution_mode": "plan_based",
            "safe_to_apply_directly": all(a.get("safe_for_execution", False) for a in planned_actions),
            "candidate_actions": planned_actions,
            "would_apply_actions": [a["representative_candidate_key"] for a in planned_actions if a.get("safe_for_execution")],
            "would_skip_actions": [],
            "would_block_actions": [a["representative_candidate_key"] for a in planned_actions if a.get("blocking_reason")],
            "would_change_review_state_count": sum(1 for a in planned_actions if a.get("predicted_state_change")),
            "would_change_effective_export_count": sum(1 for a in planned_actions if a.get("predicted_effective_export_change")),
            "would_trigger_reviewed_export_rebuild": any(a.get("predicted_rebuild_impact") for a in planned_actions),
            "preview_rationale": "Test dry run.",
        },
        "summary_stats": {"total_candidate_actions": len(planned_actions)},
        "blockers": [],
    }


def _make_guardrails(safe_count: int, manual_count: int, blocked_count: int) -> dict[str, Any]:
    if safe_count > 0 and manual_count == 0 and blocked_count == 0:
        decision = "allow_full_safe_execution"
    elif safe_count > 0 and (manual_count > 0 or blocked_count > 0):
        decision = "allow_partial_safe_execution"
    elif blocked_count > 0 and safe_count == 0:
        decision = "preview_only"
    else:
        decision = "allow_partial_safe_execution"
    return {
        "guardrail_result": {
            "execution_decision": decision,
            "safe_actions_count": safe_count,
            "manual_actions_count": manual_count,
            "blocked_actions_count": blocked_count,
        },
        "summary_stats": {"safe_actions_count": safe_count, "manual_actions_count": manual_count, "blocked_actions_count": blocked_count},
        "blockers": [],
    }


def _make_plans(plan_id: str, target_keys: list[str], safe_keys: list[str], manual_keys: list[str], blocked_keys: list[str]) -> dict[str, Any]:
    safe_groups = [{"batch_action_name": "approve_all_fast_path", "target_keys": safe_keys, "safe_to_execute": True}] if safe_keys else []
    manual_groups = [{"group_type": "manual_review", "target_keys": manual_keys, "count": len(manual_keys)}] if manual_keys else []
    esc_groups = [{"escalation_type": "conflict", "target_keys": blocked_keys, "count": len(blocked_keys)}] if blocked_keys else []
    return {
        "review_session_plans": [{
            "plan_id": plan_id, "reviewer_id": "r1", "plan_type": "mixed_priority_session",
            "plan_priority": "high", "target_reel_keys": target_keys,
            "safe_batch_action_groups": safe_groups, "manual_review_groups": manual_groups, "escalation_groups": esc_groups,
        }],
        "summary_stats": {"total_plans": 1},
    }


def _make_presets() -> dict[str, Any]:
    return {"session_plan_presets": [], "summary_stats": {"total_presets": 0}}


class TestBatch104ReviewExecutionConsole:
    """Test review execution console builder."""

    def test_console_summary_generates(self):
        """Confirm console summary generates with expected structure."""
        cfg = PipelineConfig(review_execution_console_enabled=True)
        dry_run = _make_dry_run([{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "planned_action": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "blocking_reason": None, "predicted_state_change": True, "predicted_effective_export_change": True, "predicted_rebuild_impact": True}])
        guardrails = _make_guardrails(1, 0, 0)
        plans = _make_plans("plan_r1_safe", ["a"], ["a"], [], [])
        presets = _make_presets()

        result = build_review_execution_console(dry_run, guardrails, plans, presets, config=cfg, plan_id="plan_r1_safe")

        assert result["execution_console"] is not None
        console = result["execution_console"]
        assert "planned_actions" in console
        assert "confirmation_checklist" in console
        assert "ready_for_execution_actions" in console
        assert "blocked_actions" in console

    def test_safe_only_plan_produces_ready_for_safe_execution(self):
        """Confirm safe-only plan gets console_status=ready_for_safe_execution."""
        cfg = PipelineConfig(review_execution_console_enabled=True)
        dry_run = _make_dry_run([{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "planned_action": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "blocking_reason": None, "predicted_state_change": True, "predicted_effective_export_change": True, "predicted_rebuild_impact": True}])
        guardrails = _make_guardrails(1, 0, 0)
        plans = _make_plans("plan_r1_safe", ["a"], ["a"], [], [])
        presets = _make_presets()

        result = build_review_execution_console(dry_run, guardrails, plans, presets, config=cfg, plan_id="plan_r1_safe")

        console = result["execution_console"]
        assert console["console_status"] == "ready_for_safe_execution"

    def test_mixed_plan_produces_mixed_confirmation_required(self):
        """Confirm mixed plan gets console_status=mixed_confirmation_required."""
        cfg = PipelineConfig(review_execution_console_enabled=True)
        dry_run = _make_dry_run([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "planned_action": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "blocking_reason": None, "predicted_state_change": True, "predicted_effective_export_change": False, "predicted_rebuild_impact": False},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "planned_action": "manual_review", "safe_for_execution": False, "requires_manual_confirmation": True, "blocking_reason": None, "predicted_state_change": False, "predicted_effective_export_change": False, "predicted_rebuild_impact": False},
        ])
        guardrails = _make_guardrails(1, 1, 0)
        plans = _make_plans("plan_r1_mixed", ["a", "b"], ["a"], ["b"], [])
        presets = _make_presets()

        result = build_review_execution_console(dry_run, guardrails, plans, presets, config=cfg, plan_id="plan_r1_mixed")

        console = result["execution_console"]
        assert console["console_status"] == "mixed_confirmation_required"

    def test_manual_only_plan_blocked_or_confirmation_required(self):
        """Confirm manual-only plan gets blocked or mixed_confirmation_required."""
        cfg = PipelineConfig(review_execution_console_enabled=True)
        dry_run = _make_dry_run([{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "planned_action": "manual_review", "safe_for_execution": False, "requires_manual_confirmation": True, "blocking_reason": None, "predicted_state_change": False, "predicted_effective_export_change": False, "predicted_rebuild_impact": False}])
        guardrails = _make_guardrails(0, 1, 0)
        plans = _make_plans("plan_r1_manual", ["a"], [], ["a"], [])
        presets = _make_presets()

        result = build_review_execution_console(dry_run, guardrails, plans, presets, config=cfg, plan_id="plan_r1_manual")

        console = result["execution_console"]
        assert console["console_status"] in ("mixed_confirmation_required", "ready_for_confirmation")

    def test_checklist_entries_generated(self):
        """Confirm confirmation checklist is populated for safe plans."""
        cfg = PipelineConfig(review_execution_console_enabled=True, review_execution_console_require_checklists=True)
        dry_run = _make_dry_run([{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "planned_action": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "blocking_reason": None, "predicted_state_change": True, "predicted_effective_export_change": True, "predicted_rebuild_impact": True}])
        guardrails = _make_guardrails(1, 0, 0)
        plans = _make_plans("plan_r1_safe", ["a"], ["a"], [], [])
        presets = _make_presets()

        result = build_review_execution_console(dry_run, guardrails, plans, presets, config=cfg, plan_id="plan_r1_safe")

        console = result["execution_console"]
        assert len(console["confirmation_checklist"]) >= 1
        checklist = console["confirmation_checklist"][0]
        assert "checklist_item_id" in checklist
        assert checklist["required"] is True

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same console."""
        cfg = PipelineConfig(review_execution_console_enabled=True)
        dry_run = _make_dry_run([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "planned_action": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "blocking_reason": None, "predicted_state_change": True, "predicted_effective_export_change": False, "predicted_rebuild_impact": False},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "planned_action": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "blocking_reason": None, "predicted_state_change": False, "predicted_effective_export_change": False, "predicted_rebuild_impact": False},
        ])
        guardrails = _make_guardrails(2, 0, 0)
        plans = _make_plans("plan_r1_safe", ["a", "b"], ["a", "b"], [], [])
        presets = _make_presets()

        r1 = build_review_execution_console(dry_run, guardrails, plans, presets, config=cfg, plan_id="plan_r1_safe")
        r2 = build_review_execution_console(dry_run, guardrails, plans, presets, config=cfg, plan_id="plan_r1_safe")

        # Console ID differs (uuid), but planned actions order and status should match.
        c1_actions = [(a["representative_candidate_key"], a["initial_console_state"]) for a in r1["execution_console"]["planned_actions"]]
        c2_actions = [(a["representative_candidate_key"], a["initial_console_state"]) for a in r2["execution_console"]["planned_actions"]]
        assert c1_actions == c2_actions

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_execution_console_summary.json written."""
        cfg = PipelineConfig(review_execution_console_enabled=True)
        dry_run = _make_dry_run([{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "planned_action": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "blocking_reason": None, "predicted_state_change": True, "predicted_effective_export_change": False, "predicted_rebuild_impact": False}])
        guardrails = _make_guardrails(1, 0, 0)
        plans = _make_plans("plan_r1_safe", ["a"], ["a"], [], [])
        presets = _make_presets()

        result = build_review_execution_console(dry_run, guardrails, plans, presets, config=cfg, plan_id="plan_r1_safe")

        from football_pipeline.io import write_review_execution_console_summary
        write_review_execution_console_summary(tmp_path / "review_execution_console_summary.json", result)

        data = json.loads((tmp_path / "review_execution_console_summary.json").read_text(encoding="utf-8"))
        assert "execution_console" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_execution_console_enabled=False)
        result = build_review_execution_console({}, {}, {}, {}, config=cfg, plan_id="plan_r1_abc")

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_execution_console_disabled"
        assert result["execution_console"] is None
