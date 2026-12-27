"""
Batch 91: Review Session Actions + Conditional Reviewed Export Rebuild Tests

Tests that review session actions can be applied from queue context,
reviewed export rebuilds only when effective export changed,
and session summary is written correctly.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_session_actions import (
    apply_queue_batch_action,
    run_review_session_actions,
)


def _build_queue(keys: list[str]) -> dict[str, Any]:
    entries = []
    for i, key in enumerate(keys):
        review_state = "unreviewed"
        if key == "a":
            review_state = "approved"
        elif key == "b":
            review_state = "rejected"
        elif key == "c":
            review_state = "overridden_for_export"

        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_state": review_state,
            "queue_priority": "review_needed" if review_state == "unreviewed" else "review_confirmed",
            "changed_since_last_run": key == "d",  # d is material change
            "delta_reasons": ["confidence_changed_materially"] if key == "d" else [],
            "selected_for_export": i == 0,  # Only first is selected
            "effective_selected_for_export": i == 0 or key == "c",
            "confidence": 0.9 - i * 0.2,
            "rank": i + 1,
            "rationale": f"Rationale for {key}.",
        })
    return {"all_queue_entries": entries}


def _build_actions(keys: list[str]) -> dict[str, Any]:
    records = []
    for i, key in enumerate(keys):
        review_status = "unreviewed"
        if key == "a":
            review_status = "approved"
        elif key == "b":
            review_status = "rejected"
        elif key == "c":
            review_status = "overridden_for_export"

        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_status": review_status,
            "pinned": False,
            "reviewer_note": None,
            "override_selected_for_export": key == "c",
            "override_reason": "Override." if key == "c" else None,
            "final_review_state": review_status,
            "original_selected_for_export": i == 0,
            "effective_selected_for_export": i == 0 or key == "c",
        })
    return {"all_review_actions": records}


class TestBatch91ReviewSessionActions:
    """Test review session actions and conditional reviewed export rebuild."""

    def test_review_session_approve_all_pending_selected(self, tmp_path: Path):
        """Confirm approve_all_pending_selected works correctly."""
        queue = _build_queue(["e", "f", "a", "b", "c"])  # e, f are unreviewed
        actions = _build_actions(["e", "f", "a", "b", "c"])

        # Make e selected for export
        for entry in queue["all_queue_entries"]:
            if entry["representative_candidate_key"] == "e":
                entry["selected_for_export"] = True
                entry["review_state"] = "unreviewed"
            if entry["representative_candidate_key"] == "f":
                entry["selected_for_export"] = False  # f not selected
                entry["review_state"] = "unreviewed"

        for rec in actions["all_review_actions"]:
            if rec["representative_candidate_key"] == "e":
                rec["original_selected_for_export"] = True
                rec["effective_selected_for_export"] = True
            if rec["representative_candidate_key"] == "f":
                rec["original_selected_for_export"] = False
                rec["effective_selected_for_export"] = False

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_session_actions_enabled=True)

        result = run_review_session_actions(
            queue,
            actions,
            job_dir=tmp_path,
            config=cfg,
            requested_actions=[{"action_name": "approve_all_pending_selected"}],
        )

        # e should be matched and approved
        assert len(result["matched_reels"]) >= 1
        matched_keys = [m["representative_candidate_key"] for m in result["matched_reels"]]
        assert "e" in matched_keys

        # f should be skipped (not selected)
        skipped_keys = [s["representative_candidate_key"] for s in result["skipped_reels"]]
        assert "f" in skipped_keys

        # a, b, c should be skipped (not pending)
        assert "a" in skipped_keys
        assert "b" in skipped_keys
        assert "c" in skipped_keys

    def test_review_session_reject_all_pending_low_confidence(self, tmp_path: Path):
        """Confirm reject_all_pending_low_confidence works correctly."""
        queue = _build_queue(["g", "h"])
        actions = _build_actions(["g", "h"])

        # Set g low confidence, h high confidence
        for entry in queue["all_queue_entries"]:
            key = entry["representative_candidate_key"]
            if key == "g":
                entry["confidence"] = 0.25  # Below threshold
            elif key == "h":
                entry["confidence"] = 0.75  # Above threshold

        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            review_session_actions_enabled=True,
            review_session_low_confidence_threshold=0.50,
        )

        result = run_review_session_actions(
            queue,
            actions,
            job_dir=tmp_path,
            config=cfg,
            requested_actions=[{"action_name": "reject_all_pending_low_confidence"}],
        )

        # g should be matched and rejected
        matched_keys = [m["representative_candidate_key"] for m in result["matched_reels"]]
        assert "g" in matched_keys

        # h should be skipped (high confidence)
        skipped_keys = [s["representative_candidate_key"] for s in result["skipped_reels"]]
        assert "h" in skipped_keys

    def test_review_session_pin_all_material_change_items(self, tmp_path: Path):
        """Confirm pin_all_material_change_items works correctly."""
        queue = _build_queue(["d", "a", "b"])  # d is material change
        actions = _build_actions(["d", "a", "b"])

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_session_actions_enabled=True)

        result = run_review_session_actions(
            queue,
            actions,
            job_dir=tmp_path,
            config=cfg,
            requested_actions=[{"action_name": "pin_all_material_change_items"}],
        )

        # d should be matched and pinned
        matched_keys = [m["representative_candidate_key"] for m in result["matched_reels"]]
        assert "d" in matched_keys

        # a, b should be skipped
        skipped_keys = [s["representative_candidate_key"] for s in result["skipped_reels"]]
        assert "a" in skipped_keys
        assert "b" in skipped_keys

        # No rebuild triggered (pin doesn't change effective export)
        assert result["rebuild_triggered"] is False

    def test_review_session_rebuild_only_when_effective_export_changes(self, tmp_path: Path):
        """Confirm rebuild triggers only when effective export state changes."""
        # Case 1: pin only -> no rebuild
        queue1 = _build_queue(["d"])
        actions1 = _build_actions(["d"])

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_session_actions_enabled=True)

        result1 = run_review_session_actions(
            queue1, actions1, job_dir=tmp_path / "pin_only", config=cfg,
            requested_actions=[{"action_name": "pin_all_material_change_items"}],
        )
        assert result1["rebuild_triggered"] is False

        # Case 2: reject a selected reel -> effective changes -> rebuild
        # Create dummy original export file
        orig_export_dir = tmp_path / "reject_selected"
        orig_export_dir.mkdir(parents=True, exist_ok=True)
        orig_export_path = orig_export_dir / "final_candidate_reel_export_summary.json"
        reel_path = orig_export_dir / "reels" / "e.mp4"
        reel_path.parent.mkdir(parents=True, exist_ok=True)
        reel_path.write_text("dummy", encoding="utf-8")

        orig_export_path.write_text(json.dumps({
            "selected_reels": [{
                "representative_candidate_key": "e",
                "representative_candidate_label": "Player e",
                "final_reel_rank": 1,
                "final_reel_score": 0.90,
                "raw_reel_path": str(reel_path),
                "presented_reel_path": str(reel_path),
            }],
            "excluded_reels": [],
        }), encoding="utf-8")

        queue2 = {"all_queue_entries": [{
            "representative_candidate_key": "e",
            "representative_candidate_label": "Player e",
            "review_state": "unreviewed",
            "selected_for_export": True,
            "effective_selected_for_export": True,
            "confidence": 0.30,  # Low confidence to trigger reject
            "rank": 1,
            "delta_reasons": [],
            "changed_since_last_run": False,
        }]}
        actions2 = {"all_review_actions": [{
            "representative_candidate_key": "e",
            "representative_candidate_label": "Player e",
            "review_status": "unreviewed",
            "original_selected_for_export": True,
            "effective_selected_for_export": True,
            "pinned": False,
            "reviewer_note": None,
            "override_selected_for_export": False,
            "override_reason": None,
            "final_review_state": "pending_review",
        }]}

        cfg2 = PipelineConfig(
            workspace_dir=str(orig_export_dir),
            review_session_actions_enabled=True,
            review_session_low_confidence_threshold=0.50,
        )

        result2 = run_review_session_actions(
            queue2, actions2, job_dir=orig_export_dir, config=cfg2,
            requested_actions=[{"action_name": "reject_all_pending_low_confidence"}],
        )
        # Reject changes effective from True to False -> rebuild triggered
        assert result2["effective_export_changed"] is True
        assert result2["rebuild_triggered"] is True

    def test_review_session_deterministic_ordering(self, tmp_path: Path):
        """Confirm same inputs produce same matched/changed/skipped order."""
        queue = _build_queue(["a", "b", "c", "d"])
        actions = _build_actions(["a", "b", "c", "d"])

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_session_actions_enabled=True)

        result1 = run_review_session_actions(
            queue, actions, job_dir=tmp_path / "run1", config=cfg,
            requested_actions=[{"action_name": "pin_all_material_change_items"}],
        )
        result2 = run_review_session_actions(
            queue, actions, job_dir=tmp_path / "run2", config=cfg,
            requested_actions=[{"action_name": "pin_all_material_change_items"}],
        )

        assert result1["matched_reels"] == result2["matched_reels"]
        assert result1["skipped_reels"] == result2["skipped_reels"]

    def test_review_session_preserves_original_machine_decisions(self, tmp_path: Path):
        """Confirm original_selected_for_export remains unchanged after batch actions."""
        queue = _build_queue(["e", "f"])
        actions = _build_actions(["e", "f"])

        for rec in actions["all_review_actions"]:
            key = rec["representative_candidate_key"]
            if key == "e":
                rec["original_selected_for_export"] = True
                rec["effective_selected_for_export"] = True
            elif key == "f":
                rec["original_selected_for_export"] = False
                rec["effective_selected_for_export"] = False

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_session_actions_enabled=True)

        result = run_review_session_actions(
            queue, actions, job_dir=tmp_path, config=cfg,
            requested_actions=[{"action_name": "reject_all_pending_low_confidence"}],
        )

        # Check original decisions preserved
        updated = result["updated_review_actions_summary"]["all_review_actions"]
        updated_by_key = {r["representative_candidate_key"]: r for r in updated}

        assert updated_by_key["e"]["original_selected_for_export"] is True
        assert updated_by_key["f"]["original_selected_for_export"] is False

    def test_review_session_summary_written(self, tmp_path: Path):
        """Confirm review session summary result contains required fields."""
        queue = _build_queue(["a"])
        actions = _build_actions(["a"])

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_session_actions_enabled=True)

        result = run_review_session_actions(
            queue, actions, job_dir=tmp_path, config=cfg,
            requested_actions=[{"action_name": "pin_all_material_change_items"}],
        )

        # Check all required fields are present in result
        assert "session_id" in result
        assert result["session_id"] is not None
        assert "requested_actions" in result
        assert "applied_actions" in result
        assert "matched_reels" in result
        assert "changed_reels" in result
        assert "skipped_reels" in result
        assert "effective_export_changed" in result
        assert "rebuild_triggered" in result
        assert "updated_review_actions_summary" in result
        assert "summary_stats" in result
        assert "blockers" in result

        # Verify summary stats
        stats = result["summary_stats"]
        assert "before_effective_selected_count" in stats
        assert "after_effective_selected_count" in stats
        assert "total_actions_applied" in stats
        assert "total_matched" in stats
        assert "total_changed" in stats
        assert "total_skipped" in stats

    def test_review_session_clear_all_pins_for_stable_reviewed(self, tmp_path: Path):
        """Confirm pinned stable reviewed entries become unpinned."""
        queue = {"all_queue_entries": [{
            "representative_candidate_key": "a",
            "representative_candidate_label": "Player a",
            "review_state": "approved",
            "changed_since_last_run": False,
            "delta_reasons": [],
        }]}
        actions = {"all_review_actions": [{
            "representative_candidate_key": "a",
            "representative_candidate_label": "Player a",
            "review_status": "approved",
            "pinned": True,
            "original_selected_for_export": True,
            "effective_selected_for_export": True,
        }]}

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_session_actions_enabled=True)

        result = run_review_session_actions(
            queue, actions, job_dir=tmp_path, config=cfg,
            requested_actions=[{"action_name": "clear_all_pins_for_stable_reviewed"}],
        )

        # a should be matched and unpinned
        matched_keys = [m["representative_candidate_key"] for m in result["matched_reels"]]
        assert "a" in matched_keys

        # No rebuild triggered (effective unchanged)
        assert result["rebuild_triggered"] is False

        # Verify unpinned
        updated = result["updated_review_actions_summary"]["all_review_actions"]
        a_rec = next(r for r in updated if r["representative_candidate_key"] == "a")
        assert a_rec["pinned"] is False

    def test_review_session_max_actions_guard(self, tmp_path: Path):
        """Confirm excessive requested actions are trimmed explicitly."""
        queue = _build_queue(["a"])
        actions = _build_actions(["a"])

        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            review_session_actions_enabled=True,
            review_session_max_actions_per_run=2,
        )

        # Request 5 actions
        requested = [{"action_name": f"action_{i}"} for i in range(5)]

        result = run_review_session_actions(
            queue, actions, job_dir=tmp_path, config=cfg,
            requested_actions=requested,
        )

        # Should be trimmed to 2
        assert len(result["applied_actions"]) <= 2
        assert len(result["requested_actions"]) <= 2
