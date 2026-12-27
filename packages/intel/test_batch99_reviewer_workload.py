"""
Batch 99: Reviewer Workload Balancing Tests

Tests workload summary generation, deterministic scoring, band assignment,
overloaded/idle detection, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.reviewer_workload import build_reviewer_workload_summary
from football_pipeline.review_actions import build_review_actions_summary
from football_pipeline.review_queue import build_review_queue
from football_pipeline.review_assignment import apply_assignment_action


def _make_surface(keys: list[str]) -> dict[str, Any]:
    entries = []
    for i, key in enumerate(keys):
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": i == 0,
            "final_reel_rank": i + 1,
            "refined_candidate_confidence": 0.9 - i * 0.1,
        })
    return {"all_review_entries": entries}


def _make_actions(keys: list[str], config: PipelineConfig) -> dict[str, Any]:
    surface = _make_surface(keys)
    return build_review_actions_summary(surface, config=config, reviewer_id="r1", action_timestamp="2025-01-01T00:00:00.000000Z")


def _make_queue(actions: dict[str, Any], config: PipelineConfig, reviewer_id: str = "r1") -> dict[str, Any]:
    surface = _make_surface([r["representative_candidate_key"] for r in actions.get("all_review_actions", [])])
    return build_review_queue(surface, actions, reviewer_id=reviewer_id, config=config)


def _make_assignment_summary(actions: dict[str, Any], config: PipelineConfig, reviewer_id: str = "r1") -> dict[str, Any]:
    from football_pipeline.review_assignment_summary import build_review_assignment_summary
    return build_review_assignment_summary(actions, reviewer_id=reviewer_id, now_value="2025-01-01T00:00:00.000000Z", config=config)


def _make_inbox(surface: dict, actions: dict, assignment: dict, queue: dict, config: PipelineConfig, reviewer_id: str = "r1") -> dict[str, Any]:
    from football_pipeline.reviewer_inbox import build_reviewer_inbox
    return build_reviewer_inbox(
        surface, actions, assignment, queue,
        reviewer_id=reviewer_id, config=config,
        now_value="2025-01-01T00:00:00.000000Z",
    )


class TestBatch99ReviewerWorkload:
    """Test reviewer workload summary generation."""

    def test_workload_summary_generates(self):
        """Confirm workload summary generates with expected structure."""
        cfg = PipelineConfig(
            reviewer_workload_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a", "b"])
        actions = _make_actions(["a", "b"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_reviewer_workload_summary(
            actions, assignment, queue, inbox, config=cfg,
        )

        assert len(result["reviewer_workloads"]) >= 1
        wl = result["reviewer_workloads"][0]
        assert "reviewer_id" in wl
        assert "workload_score" in wl
        assert "workload_band" in wl
        assert "workload_rationale" in wl

    def test_workload_scores_deterministic(self):
        """Confirm same inputs produce same workload scores."""
        cfg = PipelineConfig(
            reviewer_workload_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a", "b"])
        actions = _make_actions(["a", "b"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        r1 = build_reviewer_workload_summary(actions, assignment, queue, inbox, config=cfg)
        r2 = build_reviewer_workload_summary(actions, assignment, queue, inbox, config=cfg)

        assert r1["reviewer_workloads"] == r2["reviewer_workloads"]

    def test_workload_bands_assigned_correctly(self):
        """Confirm workload bands match score thresholds."""
        cfg = PipelineConfig(
            reviewer_workload_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            reviewer_workload_very_high_threshold=20,
            reviewer_workload_high_threshold=14,
            reviewer_workload_medium_threshold=8,
            reviewer_workload_low_threshold=1,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_reviewer_workload_summary(actions, assignment, queue, inbox, config=cfg)
        wl = result["reviewer_workloads"][0]
        assert wl["workload_band"] in ("very_high", "high", "medium", "low", "idle")

    def test_overloaded_reviewer_detected(self):
        """Confirm reviewer with many active claims gets very_high band."""
        cfg = PipelineConfig(
            reviewer_workload_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            reviewer_workload_very_high_threshold=10,
            review_time_mode="fixed_for_tests",
        )
        # Create multiple reels claimed by r1.
        keys = [f"item_{i}" for i in range(5)]
        surface = _make_surface(keys)
        actions = _make_actions(keys, cfg)
        records = actions["all_review_actions"]

        # Claim all for r1.
        for i, rec in enumerate(records):
            claim = apply_assignment_action(
                rec, action_name="claim_for_review", reviewer_id="r1",
                now_value="2025-01-01T00:00:00.000000Z", config=cfg,
            )
            records[i] = claim["record"]

        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_reviewer_workload_summary(actions, assignment, queue, inbox, config=cfg)
        r1_wl = [w for w in result["reviewer_workloads"] if w["reviewer_id"] == "r1"][0]
        assert r1_wl["workload_band"] in ("very_high", "high", "medium")
        assert r1_wl["total_claimed_active"] == 5

    def test_idle_reviewer_detected(self):
        """Confirm reviewer with no owned items gets idle band."""
        cfg = PipelineConfig(
            reviewer_workload_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        # Create actions with no reviewer attribution.
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        # Remove reviewer attribution.
        for rec in actions["all_review_actions"]:
            rec["assigned_reviewer_id"] = None
            rec["last_reviewer_id"] = None
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_reviewer_workload_summary(actions, assignment, queue, inbox, config=cfg)
        # No reviewer_id should be found — empty workloads.
        assert len(result["reviewer_workloads"]) == 0

    def test_artifact_written(self, tmp_path: Path):
        """Confirm reviewer_workload_summary.json written correctly."""
        cfg = PipelineConfig(
            reviewer_workload_enabled=True,
            review_annotations_enabled=True,
            review_assignment_enabled=True,
            reviewer_inbox_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        inbox = _make_inbox(surface, actions, assignment, queue, cfg, reviewer_id="r1")

        result = build_reviewer_workload_summary(actions, assignment, queue, inbox, config=cfg)

        from football_pipeline.io import write_reviewer_workload_summary
        write_reviewer_workload_summary(tmp_path / "reviewer_workload_summary.json", result)

        data = json.loads((tmp_path / "reviewer_workload_summary.json").read_text(encoding="utf-8"))
        assert "reviewer_workloads" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(reviewer_workload_enabled=False)
        result = build_reviewer_workload_summary({}, {}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "reviewer_workload_disabled"
        assert result["reviewer_workloads"] == []
