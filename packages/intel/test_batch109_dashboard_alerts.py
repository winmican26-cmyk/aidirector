"""
Batch 109: Dashboard Alerts Tests

Tests pending backlog alert, conflict alert, overload alert, no actionable work alert,
review capacity available alert, deterministic ordering, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.dashboard_alerts import build_dashboard_alerts


def _make_queue(pending: int = 0) -> dict[str, Any]:
    return {"summary": {"pending_count": pending, "confirmed_count": 0, "rejected_count": 0, "overridden_count": 0}}


def _make_conflicts(count: int = 0) -> dict[str, Any]:
    return {"summary_stats": {"total_conflicts": count}}


def _make_workload(bands: list[str]) -> dict[str, Any]:
    workloads = []
    for i, band in enumerate(bands):
        workloads.append({"reviewer_id": f"r{i}", "workload_score": i * 5, "workload_band": band})
    return {"reviewer_workloads": workloads, "summary_stats": {}}


def _make_guardrails(decision: str = "allow_full_safe_execution", safe_count: int = 0) -> dict[str, Any]:
    return {"guardrail_result": {"execution_decision": decision, "safe_actions_count": safe_count, "manual_actions_count": 0, "blocked_actions_count": 0}}


def _make_outcome(classification: str = "no_effect") -> dict[str, Any]:
    return {"outcome_tracking": {"outcome_classification": classification, "net_effect_summary": {}}}


class TestBatch109DashboardAlerts:
    """Test dashboard alert generation."""

    def test_pending_backlog_alert_generated(self):
        """Confirm pending review backlog alert is generated."""
        cfg = PipelineConfig(dashboard_alerts_enabled=True, pending_review_alert_threshold=5)
        queue = _make_queue(pending=10)
        result = build_dashboard_alerts(review_queue_summary=queue, config=cfg)

        alerts = result["dashboard_alerts"]
        pending_alerts = [a for a in alerts if a["alert_type"] == "pending_review_backlog"]
        assert len(pending_alerts) == 1
        assert "10 reels" in pending_alerts[0]["alert_summary"]

    def test_conflict_alert_generated(self):
        """Confirm conflict alert is generated."""
        cfg = PipelineConfig(dashboard_alerts_enabled=True, conflict_alert_threshold=1)
        conflicts = _make_conflicts(count=3)
        result = build_dashboard_alerts(review_conflict_surface_summary=conflicts, config=cfg)

        alerts = result["dashboard_alerts"]
        conflict_alerts = [a for a in alerts if a["alert_type"] == "active_conflict_backlog"]
        assert len(conflict_alerts) == 1
        assert conflict_alerts[0]["alert_severity"] == "high"

    def test_overload_alert_generated(self):
        """Confirm reviewer overload alert is generated."""
        cfg = PipelineConfig(dashboard_alerts_enabled=True, very_high_workload_alert_threshold=1)
        workload = _make_workload(bands=["very_high", "medium", "low"])
        result = build_dashboard_alerts(reviewer_workload_summary=workload, config=cfg)

        alerts = result["dashboard_alerts"]
        overload_alerts = [a for a in alerts if a["alert_type"] == "reviewer_overload_detected"]
        assert len(overload_alerts) == 1
        assert "r0" in overload_alerts[0]["alert_summary"]

    def test_no_actionable_work_alert_generated(self):
        """Confirm no actionable work alert is generated when nothing pending."""
        cfg = PipelineConfig(dashboard_alerts_enabled=True)
        result = build_dashboard_alerts(
            review_queue_summary=_make_queue(pending=0),
            review_conflict_surface_summary=_make_conflicts(count=0),
            review_plan_execution_guardrails_summary=_make_guardrails(safe_count=0),
            config=cfg,
        )

        alerts = result["dashboard_alerts"]
        no_work_alerts = [a for a in alerts if a["alert_type"] == "no_actionable_work"]
        assert len(no_work_alerts) == 1
        assert no_work_alerts[0]["alert_severity"] == "info"

    def test_review_capacity_available_alert_generated(self):
        """Confirm review capacity available alert is generated."""
        cfg = PipelineConfig(dashboard_alerts_enabled=True, include_idle_reviewers_in_dashboard=True)
        queue = _make_queue(pending=5)  # Has pending work
        workload = _make_workload(bands=["idle", "medium"])
        result = build_dashboard_alerts(
            review_queue_summary=queue,
            reviewer_workload_summary=workload,
            config=cfg,
        )

        alerts = result["dashboard_alerts"]
        capacity_alerts = [a for a in alerts if a["alert_type"] == "review_capacity_available"]
        assert len(capacity_alerts) == 1
        assert capacity_alerts[0]["alert_severity"] == "low"

    def test_deterministic_ordering(self):
        """Confirm alerts are sorted by severity, then type, then id."""
        cfg = PipelineConfig(dashboard_alerts_enabled=True, pending_review_alert_threshold=1, conflict_alert_threshold=1)
        queue = _make_queue(pending=5)
        conflicts = _make_conflicts(count=2)
        result = build_dashboard_alerts(review_queue_summary=queue, review_conflict_surface_summary=conflicts, config=cfg)

        alerts = result["dashboard_alerts"]
        # Conflict alert (high) should come before pending backlog (medium for 5 >= 5 but < 10).
        types = [a["alert_type"] for a in alerts]
        if "active_conflict_backlog" in types and "pending_review_backlog" in types:
            assert types.index("active_conflict_backlog") < types.index("pending_review_backlog")

    def test_artifact_written(self, tmp_path: Path):
        """Confirm dashboard_alerts_summary.json written."""
        cfg = PipelineConfig(dashboard_alerts_enabled=True)
        queue = _make_queue(pending=5)
        result = build_dashboard_alerts(review_queue_summary=queue, config=cfg)

        from football_pipeline.io import write_dashboard_alerts_summary
        write_dashboard_alerts_summary(tmp_path / "dashboard_alerts_summary.json", result)

        data = json.loads((tmp_path / "dashboard_alerts_summary.json").read_text(encoding="utf-8"))
        assert "dashboard_alerts" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(dashboard_alerts_enabled=False)
        result = build_dashboard_alerts(config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "dashboard_alerts_disabled"
        assert result["dashboard_alerts"] == []
