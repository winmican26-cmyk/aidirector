"""
Batch 109: Operator Dashboard Summary Tests

Tests dashboard generation from partial inputs, job overview counts, review pressure,
reviewer capacity, execution status, top attention candidates, top boosted candidates,
alert propagation, rationale generation, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.operator_dashboard_summary import build_operator_dashboard_summary


def _make_surface(total: int = 5, selected: int = 2) -> dict[str, Any]:
    entries = []
    for i in range(total):
        entries.append({
            "representative_candidate_key": f"c{i}",
            "representative_candidate_label": f"Candidate {i}",
            "selected_for_export": i < selected,
            "final_reel_rank": i + 1,
            "refined_candidate_confidence": 0.9 - i * 0.1,
        })
    return {"all_review_entries": entries}


def _make_queue(pending: int = 2, confirmed: int = 1, rejected: int = 1, overridden: int = 1, new_candidates: int = 1, material_changes: int = 1, needs_attention: int = 3) -> dict[str, Any]:
    queue_entries = []
    for i in range(pending + confirmed + rejected + overridden):
        queue_entries.append({
            "representative_candidate_key": f"c{i}",
            "representative_candidate_label": f"Candidate {i}",
            "queue_priority": "review_needed" if i < pending else "review_confirmed",
            "selected_for_export": i < 2,
            "effective_selected_for_export": i < 2,
            "confidence": 0.9 - i * 0.1,
            "changed_since_last_run": i < material_changes,
            "delta_reasons": ["newly_added_candidate"] if i < new_candidates else [],
        })
    return {
        "all_queue_entries": queue_entries,
        "summary": {
            "pending_count": pending,
            "confirmed_count": confirmed,
            "rejected_count": rejected,
            "overridden_count": overridden,
            "new_candidates_count": new_candidates,
            "material_changes_count": material_changes,
            "needs_attention_count": needs_attention,
        },
    }


def _make_assignment(active: int = 1, expired: int = 0, unassigned: int = 3, claimed_by_current: int = 1) -> dict[str, Any]:
    return {"summary_stats": {"total_assigned_active": active, "total_expired_claims": expired, "total_unassigned": unassigned, "total_assigned_to_current_reviewer": claimed_by_current}}


def _make_workload(bands: list[str] = None) -> dict[str, Any]:
    if bands is None:
        bands = ["very_high", "medium", "low", "idle"]
    workloads = []
    for i, band in enumerate(bands):
        workloads.append({"reviewer_id": f"r{i}", "workload_score": i * 5, "workload_band": band})
    return {"reviewer_workloads": workloads, "summary_stats": {}}


def _make_conflicts(count: int = 2) -> dict[str, Any]:
    return {"summary_stats": {"total_conflicts": count}}


def _make_boosts(urgent: int = 1) -> dict[str, Any]:
    entries = []
    for i in range(urgent + 2):
        entries.append({
            "representative_candidate_key": f"c{i}",
            "representative_candidate_label": f"Candidate {i}",
            "boost_score": 1.0 - i * 0.2,
            "boost_reasons": ["high confidence"],
            "boosted_priority": "urgent" if i < urgent else "high",
        })
    return {"boosted_queue_entries": entries}


def _make_recommendations() -> dict[str, Any]:
    return {"reviewer_action_recommendations": []}


def _make_plans() -> dict[str, Any]:
    return {"review_session_plans": []}


def _make_receipt(status: str = None) -> dict[str, Any]:
    return {"execution_receipt": {"receipt_status": status}}


def _make_timeline(total: int = 10, executions: int = 1, rollbacks: int = 0, latest: str = None) -> dict[str, Any]:
    return {
        "timeline": {
            "timeline_summary": {"total_events": total, "total_executions": executions, "total_rollbacks": rollbacks},
            "latest_event_time": latest,
        },
    }


def _make_alerts(count: int = 2) -> dict[str, Any]:
    alerts = []
    for i in range(count):
        alerts.append({
            "alert_id": f"alert_{i}",
            "alert_type": "test_alert",
            "alert_severity": "medium",
            "alert_title": f"Test Alert {i}",
            "alert_summary": f"Summary {i}",
            "supporting_counts": {},
            "recommended_operator_action": "Review.",
        })
    return {"dashboard_alerts": alerts, "summary_stats": {"total_alerts": count}}


class TestBatch109OperatorDashboardSummary:
    """Test operator dashboard summary."""

    def test_dashboard_summary_generates_from_partial_inputs(self):
        """Confirm dashboard generates even with partial inputs."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True)
        surface = _make_surface(total=5, selected=2)
        result = build_operator_dashboard_summary(
            final_review_surface_summary=surface,
            config=cfg,
        )

        dashboard = result["dashboard"]
        assert dashboard is not None
        assert dashboard["job_overview"]["total_reels"] == 5

    def test_job_overview_counts_correct(self):
        """Confirm job overview counts are accurate."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True)
        surface = _make_surface(total=5, selected=2)
        queue = _make_queue(pending=2, confirmed=1, rejected=1, overridden=1)
        result = build_operator_dashboard_summary(
            final_review_surface_summary=surface,
            review_queue_summary=queue,
            config=cfg,
        )

        overview = result["dashboard"]["job_overview"]
        assert overview["total_reels"] == 5
        assert overview["selected_for_export"] == 2
        assert overview["pending_review"] == 2
        assert overview["reviewed_confirmed"] == 1

    def test_review_pressure_counts_correct(self):
        """Confirm review pressure counts are accurate."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True)
        queue = _make_queue(pending=2, new_candidates=1, material_changes=1, needs_attention=3)
        boosts = _make_boosts(urgent=1)
        conflicts = _make_conflicts(count=2)
        result = build_operator_dashboard_summary(
            review_queue_summary=queue,
            review_conflict_surface_summary=conflicts,
            review_queue_boosts_summary=boosts,
            config=cfg,
        )

        pressure = result["dashboard"]["review_pressure"]
        assert pressure["needs_attention_count"] == 3
        assert pressure["new_candidates_count"] == 1
        assert pressure["material_changes_count"] == 1
        assert pressure["boosted_urgent_count"] == 1
        assert pressure["conflict_count"] == 2

    def test_reviewer_capacity_counts_correct(self):
        """Confirm reviewer capacity counts are accurate."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True, include_idle_reviewers_in_dashboard=True)
        workload = _make_workload(bands=["very_high", "high", "medium", "low", "idle"])
        result = build_operator_dashboard_summary(
            reviewer_workload_summary=workload,
            config=cfg,
        )

        capacity = result["dashboard"]["reviewer_capacity"]
        assert capacity["very_high_load_count"] == 1
        assert capacity["high_load_count"] == 1
        assert capacity["medium_load_count"] == 1
        assert capacity["low_load_count"] == 1
        assert capacity["idle_count"] == 1

    def test_execution_status_counts_correct(self):
        """Confirm execution status counts are accurate."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True)
        guardrails = {"guardrail_result": {"safe_actions_count": 3, "manual_actions_count": 1, "blocked_actions_count": 2}}
        receipt = _make_receipt(status="approved_safe_subset_ready")
        result = build_operator_dashboard_summary(
            review_plan_execution_guardrails_summary=guardrails,
            review_execution_receipt_summary=receipt,
            config=cfg,
        )

        exec_status = result["dashboard"]["execution_status"]
        assert exec_status["safe_actions_ready_count"] == 3
        assert exec_status["manual_actions_pending_count"] == 1
        assert exec_status["blocked_actions_count"] == 2
        assert exec_status["receipt_status"] == "approved_safe_subset_ready"

    def test_top_attention_candidates_ordered_correctly(self):
        """Confirm top attention candidates are correctly prioritized."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True, max_operator_attention_candidates=3)
        queue = _make_queue(pending=3, confirmed=1, rejected=1)
        result = build_operator_dashboard_summary(
            review_queue_summary=queue,
            config=cfg,
        )

        candidates = result["dashboard"]["top_attention_candidates"]
        assert len(candidates) <= 3
        # review_needed should come before review_confirmed.
        priorities = [c.get("review_priority") for c in candidates]
        if "review_needed" in priorities and "review_confirmed" in priorities:
            assert priorities.index("review_needed") < priorities.index("review_confirmed")

    def test_top_boosted_candidates_ordered_correctly(self):
        """Confirm top boosted candidates are correctly ranked."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True, max_operator_boosted_candidates=3)
        boosts = _make_boosts(urgent=2)
        result = build_operator_dashboard_summary(
            review_queue_boosts_summary=boosts,
            config=cfg,
        )

        boosted = result["dashboard"]["top_boosted_candidates"]
        assert len(boosted) <= 3
        # Should be sorted by boost_score descending.
        scores = [b.get("boost_score", 0) for b in boosted]
        assert scores == sorted(scores, reverse=True)

    def test_alerts_propagated_correctly(self):
        """Confirm dashboard alerts are propagated to operator dashboard."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True)
        alerts = _make_alerts(count=2)
        result = build_operator_dashboard_summary(
            dashboard_alerts_summary=alerts,
            config=cfg,
        )

        dashboard = result["dashboard"]
        assert len(dashboard["operator_alerts"]) == 2

    def test_rationale_generated_correctly(self):
        """Confirm operator summary rationale is concise and accurate."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True)
        surface = _make_surface(total=18, selected=10)
        queue = _make_queue(pending=6)
        conflicts = _make_conflicts(count=2)
        guardrails = {"guardrail_result": {"safe_actions_count": 4}}
        result = build_operator_dashboard_summary(
            final_review_surface_summary=surface,
            review_queue_summary=queue,
            review_conflict_surface_summary=conflicts,
            review_plan_execution_guardrails_summary=guardrails,
            config=cfg,
        )

        rationale = result["dashboard"]["operator_summary_rationale"]
        assert "18 reels" in rationale
        assert "6 pending review" in rationale
        assert "2 active conflicts" in rationale
        assert "4 safe actions ready" in rationale

    def test_artifact_written(self, tmp_path: Path):
        """Confirm operator_dashboard_summary.json written."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True)
        surface = _make_surface(total=5, selected=2)
        result = build_operator_dashboard_summary(final_review_surface_summary=surface, config=cfg)

        from football_pipeline.io import write_operator_dashboard_summary
        write_operator_dashboard_summary(tmp_path / "operator_dashboard_summary.json", result)

        data = json.loads((tmp_path / "operator_dashboard_summary.json").read_text(encoding="utf-8"))
        assert "dashboard" in data
        assert "job_overview" in data["dashboard"]

    def test_no_sources_returns_blocker(self):
        """Confirm no sources returns no_dashboard_sources_available blocker."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=True)
        result = build_operator_dashboard_summary(config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "no_dashboard_sources_available"

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(operator_dashboard_summary_enabled=False)
        surface = _make_surface(total=5)
        result = build_operator_dashboard_summary(final_review_surface_summary=surface, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "operator_dashboard_summary_disabled"
        assert result["dashboard"] is None
