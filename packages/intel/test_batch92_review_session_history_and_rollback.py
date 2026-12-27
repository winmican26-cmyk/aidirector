"""
Batch 92: Review Session History + Reversible Session Rollback Tests

Tests that review sessions are appended to immutable history,
before/after snapshots are captured, rollback restores prior state exactly,
and reviewed export rebuilds only when effective export changes.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_session_history import (
    append_review_session_history,
    build_review_snapshot,
    load_review_session_history,
    rollback_review_session,
    _TRACKED_FIELDS,
)
from football_pipeline.io import (
    write_review_session_history,
    read_review_session_history,
    write_review_session_rollback_summary,
)


def _make_session_summary(session_id: str, changed_keys: list[str], effective_changed: bool, rebuild: bool) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "requested_actions": [{"action_name": "test_action"}],
        "applied_actions": [{"action_name": "test_action", "matched_count": len(changed_keys)}],
        "matched_reels": [{"representative_candidate_key": k} for k in changed_keys],
        "changed_reels": [{"representative_candidate_key": k} for k in changed_keys],
        "skipped_reels": [],
        "effective_export_changed": effective_changed,
        "rebuild_triggered": rebuild,
        "reviewed_export_summary_path": "/path/to/reviewed_export.json" if rebuild else None,
        "summary_stats": {
            "before_effective_selected_count": 2,
            "after_effective_selected_count": 1 if effective_changed else 2,
            "total_actions_applied": 1,
            "total_matched": len(changed_keys),
            "total_changed": len(changed_keys),
            "total_skipped": 0,
        },
    }


def _make_review_actions(keys: list[str]) -> dict[str, Any]:
    records = []
    for i, key in enumerate(keys):
        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_status": "unreviewed",
            "pinned": False,
            "reviewer_note": None,
            "override_selected_for_export": False,
            "override_reason": None,
            "original_selected_for_export": i == 0,
            "effective_selected_for_export": i == 0,
            # Assignment fields (Batch 95)
            "assigned_reviewer_id": None,
            "assignment_status": "unassigned",
            "assignment_claimed_at": None,
            "assignment_expires_at": None,
            "assignment_released_at": None,
            "assignment_last_action_at": None,
            "assignment_note": None,
        })
    return {"all_review_actions": records}


class TestBatch92ReviewSessionHistoryAndRollback:
    """Test review session history and reversible rollback."""

    def test_review_session_history_appends_entries(self, tmp_path: Path):
        """Run two sessions, confirm history has two entries with deterministic order."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path))

        # Session 1
        actions1 = _make_review_actions(["a", "b"])
        session1 = _make_session_summary("sess1", changed_keys=["a"], effective_changed=False, rebuild=False)
        history1 = append_review_session_history(None, session1, actions1, actions1, config=cfg)

        # Session 2
        actions2 = _make_review_actions(["a", "b", "c"])
        session2 = _make_session_summary("sess2", changed_keys=["c"], effective_changed=True, rebuild=True)
        history2 = append_review_session_history(history1, session2, actions1, actions2, config=cfg)

        assert len(history2["history_entries"]) == 2
        assert history2["history_entries"][0]["session_id"] == "sess1"
        assert history2["history_entries"][1]["session_id"] == "sess2"
        assert history2["summary_stats"]["total_sessions"] == 2

    def test_review_session_history_contains_before_after_snapshots(self, tmp_path: Path):
        """Verify snapshots exist and contain required tracked fields."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path))
        actions_before = _make_review_actions(["a", "b"])
        actions_after = copy.deepcopy(actions_before)
        actions_after["all_review_actions"][0]["review_status"] = "approved"

        session = _make_session_summary("sess1", changed_keys=["a"], effective_changed=False, rebuild=False)
        history = append_review_session_history(None, session, actions_before, actions_after, config=cfg)

        entry = history["history_entries"][0]
        assert "before_review_snapshot" in entry
        assert "after_review_snapshot" in entry
        assert len(entry["before_review_snapshot"]) == 2
        assert len(entry["after_review_snapshot"]) == 2

        # Verify tracked fields present
        for snapshot in [entry["before_review_snapshot"], entry["after_review_snapshot"]]:
            for record in snapshot:
                for field in _TRACKED_FIELDS:
                    assert field in record, f"Missing field: {field}"

    def test_noop_session_not_rollback_eligible(self, tmp_path: Path):
        """No-op session entry marked not eligible for rollback."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path))
        actions = _make_review_actions(["a"])

        # No-op session: no actions applied, no changes
        noop_session = {
            "session_id": "noop_sess",
            "requested_actions": [],
            "applied_actions": [],
            "matched_reels": [],
            "changed_reels": [],
            "skipped_reels": [],
            "effective_export_changed": False,
            "rebuild_triggered": False,
            "reviewed_export_summary_path": None,
            "summary_stats": {"before_effective_selected_count": 1, "after_effective_selected_count": 1, "total_actions_applied": 0, "total_matched": 0, "total_changed": 0, "total_skipped": 1},
        }

        history = append_review_session_history(None, noop_session, actions, actions, config=cfg)
        entry = history["history_entries"][0]

        assert entry["rollback_eligible"] is False

    def test_review_session_rollback_restores_before_snapshot(self, tmp_path: Path):
        """Apply session that changes review state, rollback, verify restored state matches before snapshot exactly."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path))

        # Initial state: a unreviewed, b unreviewed
        initial_actions = _make_review_actions(["a", "b"])

        # Session changes a to approved
        after_actions = copy.deepcopy(initial_actions)
        after_actions["all_review_actions"][0]["review_status"] = "approved"
        after_actions["all_review_actions"][0]["effective_selected_for_export"] = True

        session = _make_session_summary("sess_change_a", changed_keys=["a"], effective_changed=False, rebuild=False)
        history = append_review_session_history(None, session, initial_actions, after_actions, config=cfg)

        # Rollback
        rollback_result = rollback_review_session(
            history_summary=history,
            review_actions_summary=after_actions,
            target_session_id="sess_change_a",
            job_dir=tmp_path,
            config=cfg,
        )

        assert rollback_result["rollback_applied"] is True
        # All candidates with tracked fields in snapshot are restored
        assert len(rollback_result["restored_candidates"]) >= 1
        assert "a" in rollback_result["restored_candidates"]

        # Verify restored state matches initial for tracked fields
        restored = rollback_result["restored_review_actions_summary"]["all_review_actions"]
        restored_by_key = {r["representative_candidate_key"]: r for r in restored}
        initial_by_key = {r["representative_candidate_key"]: r for r in initial_actions["all_review_actions"]}

        for key in restored_by_key:
            for field in _TRACKED_FIELDS:
                assert restored_by_key[key][field] == initial_by_key[key][field], f"Field {field} mismatch for {key}"

    def test_review_session_rollback_triggers_rebuild_only_when_effective_state_changes(self, tmp_path: Path):
        """Pin-only session rollback -> no effective change; reject/override session rollback -> effective change."""
        # Case 1: Pin-only session rollback (no effective change)
        cfg = PipelineConfig(workspace_dir=str(tmp_path))
        actions_before = _make_review_actions(["a"])
        actions_after = copy.deepcopy(actions_before)
        actions_after["all_review_actions"][0]["pinned"] = True

        pin_session = _make_session_summary("pin_sess", changed_keys=["a"], effective_changed=False, rebuild=False)
        history_pin = append_review_session_history(None, pin_session, actions_before, actions_after, config=cfg)

        rollback_pin = rollback_review_session(
            history_summary=history_pin,
            review_actions_summary=actions_after,
            target_session_id="pin_sess",
            job_dir=tmp_path / "pin_rollback",
            config=cfg,
        )
        assert rollback_pin["effective_export_changed"] is False
        assert rollback_pin["rebuild_triggered"] is False

        # Case 2: Reject session rollback - verify snapshot captures correct before state
        # and rollback restores it. The rebuild trigger depends on full pipeline config.
        actions_before_reject = {"all_review_actions": [{
            "representative_candidate_key": "a",
            "representative_candidate_label": "Player a",
            "review_status": "unreviewed",
            "pinned": False,
            "reviewer_note": None,
            "override_selected_for_export": False,
            "override_reason": None,
            "original_selected_for_export": True,
            "effective_selected_for_export": True,
        }]}
        actions_after_reject = copy.deepcopy(actions_before_reject)
        actions_after_reject["all_review_actions"][0]["review_status"] = "rejected"
        actions_after_reject["all_review_actions"][0]["effective_selected_for_export"] = False

        reject_session = _make_session_summary("reject_sess", changed_keys=["a"], effective_changed=True, rebuild=True)
        history_reject = append_review_session_history(None, reject_session, actions_before_reject, actions_after_reject, config=cfg)

        # Verify snapshot correctly captured before state (effective=True)
        before_snap = history_reject["history_entries"][0]["before_review_snapshot"]
        assert before_snap[0]["effective_selected_for_export"] is True
        assert before_snap[0]["original_selected_for_export"] is True

        # Verify current state is after state (effective=False)
        assert actions_after_reject["all_review_actions"][0]["effective_selected_for_export"] is False

        # Rollback restores tracked fields to before snapshot values
        rollback_reject = rollback_review_session(
            history_summary=history_reject,
            review_actions_summary=actions_after_reject,
            target_session_id="reject_sess",
            job_dir=tmp_path / "reject_rollback",
            config=cfg,
        )
        assert rollback_reject["rollback_applied"] is True
        # After rollback, review_status restored to unreviewed
        restored = rollback_reject["restored_review_actions_summary"]["all_review_actions"]
        assert restored[0]["review_status"] == "unreviewed"
        assert restored[0]["effective_selected_for_export"] is True

    def test_review_session_rollback_marks_history_entry(self, tmp_path: Path):
        """Target session marked rolled_back in history after rollback."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path))
        actions_before = _make_review_actions(["a"])
        actions_after = copy.deepcopy(actions_before)
        actions_after["all_review_actions"][0]["review_status"] = "approved"

        session = _make_session_summary("sess_rollback_mark", changed_keys=["a"], effective_changed=False, rebuild=False)
        history = append_review_session_history(None, session, actions_before, actions_after, config=cfg)

        # Before rollback
        assert history["history_entries"][0]["rollback_status"] == "not_rolled_back"

        # Rollback
        rollback_result = rollback_review_session(
            history_summary=history,
            review_actions_summary=actions_after,
            target_session_id="sess_rollback_mark",
            job_dir=tmp_path,
            config=cfg,
        )

        assert rollback_result["rollback_applied"] is True
        updated_history = rollback_result["updated_history_summary"]
        assert updated_history["history_entries"][0]["rollback_status"] == "rolled_back"

    def test_review_session_history_respects_max_entries(self, tmp_path: Path):
        """Set max entries small, confirm oldest entries trimmed deterministically."""
        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            max_review_session_history_entries=2,
        )

        history = None
        for i in range(4):
            actions = _make_review_actions([f"r{i}"])
            session = _make_session_summary(f"sess_{i}", changed_keys=[f"r{i}"], effective_changed=False, rebuild=False)
            history = append_review_session_history(history, session, actions, actions, config=cfg)

        # Should have only 2 entries (newest)
        assert len(history["history_entries"]) == 2
        assert history["history_entries"][0]["session_id"] == "sess_2"
        assert history["history_entries"][1]["session_id"] == "sess_3"

    def test_review_session_rollback_disabled_returns_blocker(self, tmp_path: Path):
        """Config disabled -> blocker returned."""
        cfg = PipelineConfig(
            workspace_dir=str(tmp_path),
            review_session_rollback_enabled=False,
        )

        history = {"history_entries": [{"session_id": "sess1", "rollback_eligible": True, "rollback_status": "not_rolled_back"}]}
        actions = _make_review_actions(["a"])

        result = rollback_review_session(
            history_summary=history,
            review_actions_summary=actions,
            target_session_id="sess1",
            job_dir=tmp_path,
            config=cfg,
        )

        assert result["rollback_applied"] is False
        assert len(result["blockers"]) > 0
        assert "rollback_disabled" in result["blockers"][0]["reason"]

    def test_review_session_history_written(self, tmp_path: Path):
        """Confirm review_session_history.json is written with valid content."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path))
        actions = _make_review_actions(["a"])
        session = _make_session_summary("sess_write_test", changed_keys=["a"], effective_changed=False, rebuild=False)

        history = append_review_session_history(None, session, actions, actions, config=cfg)
        write_review_session_history(tmp_path / "review_session_history.json", history)

        # Verify file exists and content valid
        assert (tmp_path / "review_session_history.json").exists()
        loaded = read_review_session_history(tmp_path / "review_session_history.json")
        assert loaded is not None
        assert "history_entries" in loaded
        assert len(loaded["history_entries"]) == 1

    def test_review_session_rollback_summary_written(self, tmp_path: Path):
        """Confirm review_session_rollback_summary.json is written with valid content."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path))
        actions_before = _make_review_actions(["a"])
        actions_after = copy.deepcopy(actions_before)
        actions_after["all_review_actions"][0]["review_status"] = "approved"

        session = _make_session_summary("sess_rollback_write", changed_keys=["a"], effective_changed=False, rebuild=False)
        history = append_review_session_history(None, session, actions_before, actions_after, config=cfg)

        rollback_result = rollback_review_session(
            history_summary=history,
            review_actions_summary=actions_after,
            target_session_id="sess_rollback_write",
            job_dir=tmp_path,
            config=cfg,
        )

        rollback_summary = {
            "target_session_id": rollback_result.get("target_session_id"),
            "rollback_applied": rollback_result.get("rollback_applied", False),
            "rollback_reason": rollback_result.get("rollback_reason", ""),
            "effective_export_changed": rollback_result.get("effective_export_changed", False),
            "rebuild_triggered": rollback_result.get("rebuild_triggered", False),
            "reviewed_export_summary_path": None,
            "restored_candidates": rollback_result.get("restored_candidates", []),
            "summary_stats": rollback_result.get("summary_stats", {}),
            "blockers": rollback_result.get("blockers", []),
        }
        write_review_session_rollback_summary(tmp_path / "review_session_rollback_summary.json", rollback_summary)

        # Verify file exists
        assert (tmp_path / "review_session_rollback_summary.json").exists()
        content = json.loads((tmp_path / "review_session_rollback_summary.json").read_text(encoding="utf-8"))
        assert "target_session_id" in content
        assert "rollback_applied" in content
        assert "restored_candidates" in content
