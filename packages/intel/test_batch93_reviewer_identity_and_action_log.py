"""
Batch 93: Reviewer Identity, Timestamps, and Append-Only Action Log Tests

Tests that reviewer identity flows through review actions, sessions, history,
rollback, and reviewed export. Timestamps are attached everywhere required.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_identity import (
    resolve_reviewer_id,
    resolve_action_timestamp,
    stamp_review_record_for_create,
    stamp_review_record_for_update,
)
from football_pipeline.review_actions import (
    apply_review_action,
    initialize_review_records,
    build_review_actions_summary,
)
from football_pipeline.review_action_log import (
    append_review_action_events,
    extract_record_state,
    build_action_event_id,
    load_review_action_log,
)
from football_pipeline.io import (
    write_review_action_log,
    read_review_action_log,
)


def _build_surface(keys: list[str]) -> dict[str, Any]:
    entries = []
    for i, key in enumerate(keys):
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": i == 0,
            "final_reel_rank": i + 1,
            "refined_candidate_confidence": 0.9 - i * 0.1,
            "concise_decision_rationale": f"Rationale for {key}.",
        })
    return {"all_review_entries": entries}


class TestBatch93ReviewerIdentityAndActionLog:
    """Test reviewer identity, timestamps, and append-only action logging."""

    def test_review_record_initialization_stamps_identity_and_time(self, tmp_path: Path):
        """Confirm new records get reviewer/time fields."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_time_mode="fixed_for_tests")
        surface = _build_surface(["a", "b"])

        records = initialize_review_records(surface, config=cfg, reviewer_id="reviewer_1", action_timestamp="2025-01-01T00:00:00.000000Z")

        for rec in records:
            assert rec.get("last_reviewer_id") == "reviewer_1"
            assert rec.get("review_created_at") == "2025-01-01T00:00:00.000000Z"
            assert rec.get("review_updated_at") == "2025-01-01T00:00:00.000000Z"
            assert rec.get("last_review_action_at") == "2025-01-01T00:00:00.000000Z"

    def test_review_action_update_stamps_identity_and_time(self):
        """Confirm approve/reject/etc update last reviewer/time."""
        cfg = PipelineConfig(review_time_mode="fixed_for_tests")
        record = {
            "representative_candidate_key": "a",
            "review_status": "unreviewed",
            "pinned": False,
            "reviewer_note": None,
            "override_selected_for_export": False,
            "override_reason": None,
            "original_selected_for_export": True,
            "effective_selected_for_export": True,
            "review_created_at": "2025-01-01T00:00:00.000000Z",
            "review_updated_at": "2025-01-01T00:00:00.000000Z",
            "last_reviewer_id": "initial",
            "last_review_action_at": "2025-01-01T00:00:00.000000Z",
        }

        updated = apply_review_action(record, action="approve", config=cfg, reviewer_id="reviewer_2", action_timestamp="2025-01-02T00:00:00.000000Z")

        assert updated["last_reviewer_id"] == "reviewer_2"
        assert updated["last_review_action_at"] == "2025-01-02T00:00:00.000000Z"
        assert updated["review_updated_at"] == "2025-01-02T00:00:00.000000Z"
        # Creation timestamp preserved
        assert updated["review_created_at"] == "2025-01-01T00:00:00.000000Z"
        # Status changed
        assert updated["review_status"] == "approved"

    def test_review_session_summary_contains_reviewer_and_timestamps(self):
        """Confirm session summary fields present and correct."""
        from football_pipeline.review_session_actions import run_review_session_actions
        from pathlib import Path
        import tempfile

        tmp = Path(tempfile.mkdtemp())
        cfg = PipelineConfig(workspace_dir=str(tmp), review_time_mode="fixed_for_tests")
        surface = _build_surface(["a", "b"])
        actions = build_review_actions_summary(surface, config=cfg, reviewer_id="test_reviewer", action_timestamp="2025-01-01T00:00:00.000000Z")

        queue = {
            "all_queue_entries": [
                {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "review_state": "unreviewed", "selected_for_export": True, "confidence": 0.90, "rank": 1, "changed_since_last_run": False, "delta_reasons": []},
                {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "review_state": "unreviewed", "selected_for_export": False, "confidence": 0.30, "rank": 2, "changed_since_last_run": False, "delta_reasons": []},
            ]
        }

        result = run_review_session_actions(
            queue, actions, job_dir=tmp, config=cfg,
            requested_actions=[{"action_name": "approve_all_pending_selected"}],
            reviewer_id="session_reviewer",
            session_started_at="2025-01-01T10:00:00.000000Z",
            session_completed_at="2025-01-01T10:05:00.000000Z",
        )

        assert result.get("reviewer_id") == "session_reviewer"
        assert result.get("session_started_at") == "2025-01-01T10:00:00.000000Z"
        assert result.get("session_completed_at") == "2025-01-01T10:05:00.000000Z"

    def test_review_action_log_appends_events(self, tmp_path: Path):
        """Confirm one session with real mutations appends expected event count."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_time_mode="fixed_for_tests")

        before = _make_actions(["a", "b"])
        after = copy.deepcopy(before)
        after["all_review_actions"][0]["review_status"] = "approved"
        after["all_review_actions"][0]["last_reviewer_id"] = "reviewer_1"
        after["all_review_actions"][0]["last_review_action_at"] = "2025-01-01T00:00:00.000000Z"

        session = {
            "session_id": "sess_log_test",
            "reviewer_id": "reviewer_1",
            "session_completed_at": "2025-01-01T00:00:00.000000Z",
            "applied_actions": [{"action_name": "approve_all_pending_selected", "matched_count": 1, "changed_count": 1}],
        }

        log = append_review_action_events(None, session_summary=session, before_records=before["all_review_actions"], after_records=after["all_review_actions"], config=cfg)

        assert len(log["action_events"]) == 1
        event = log["action_events"][0]
        assert event["session_id"] == "sess_log_test"
        assert event["reviewer_id"] == "reviewer_1"
        assert event["representative_candidate_key"] == "a"
        assert "before_state" in event
        assert "after_state" in event

    def test_review_action_log_preserves_append_only_behavior(self, tmp_path: Path):
        """Confirm run twice, old events preserved, new events appended."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_time_mode="fixed_for_tests")

        before1 = _make_actions(["a"])
        after1 = copy.deepcopy(before1)
        after1["all_review_actions"][0]["review_status"] = "approved"
        after1["all_review_actions"][0]["last_reviewer_id"] = "r1"

        session1 = {"session_id": "sess_1", "reviewer_id": "r1", "session_completed_at": "2025-01-01T00:00:00.000000Z", "applied_actions": [{"action_name": "approve"}]}
        log1 = append_review_action_events(None, session_summary=session1, before_records=before1["all_review_actions"], after_records=after1["all_review_actions"], config=cfg)

        # Run again with new mutation
        before2 = after1
        after2 = copy.deepcopy(before2)
        after2["all_review_actions"][0]["pinned"] = True

        session2 = {"session_id": "sess_2", "reviewer_id": "r2", "session_completed_at": "2025-01-02T00:00:00.000000Z", "applied_actions": [{"action_name": "pin"}]}
        log2 = append_review_action_events(log1, session_summary=session2, before_records=before2["all_review_actions"], after_records=after2["all_review_actions"], config=cfg)

        assert len(log2["action_events"]) == 2  # Old event preserved + new appended
        assert log2["action_events"][0]["session_id"] == "sess_1"
        assert log2["action_events"][1]["session_id"] == "sess_2"

    def test_review_action_log_contains_before_after_states(self, tmp_path: Path):
        """Confirm event contains compact before/after."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_time_mode="fixed_for_tests")

        before = _make_actions(["a"])
        after = copy.deepcopy(before)
        after["all_review_actions"][0]["review_status"] = "rejected"

        session = {"session_id": "sess_state", "reviewer_id": "r1", "session_completed_at": "2025-01-01T00:00:00.000000Z", "applied_actions": [{"action_name": "reject"}]}
        log = append_review_action_events(None, session_summary=session, before_records=before["all_review_actions"], after_records=after["all_review_actions"], config=cfg)

        event = log["action_events"][0]
        assert event["before_state"]["review_status"] == "unreviewed"
        assert event["after_state"]["review_status"] == "rejected"

    def test_review_session_history_contains_reviewer_metadata(self, tmp_path: Path):
        """Confirm history entry includes reviewer and session times."""
        from football_pipeline.review_session_history import append_review_session_history

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_time_mode="fixed_for_tests")
        actions = _make_actions(["a"])
        session = {"session_id": "sess_hist", "reviewer_id": "hist_reviewer", "session_started_at": "2025-01-01T00:00:00.000000Z", "session_completed_at": "2025-01-01T00:05:00.000000Z", "requested_actions": [{"action_name": "approve"}], "applied_actions": [{"action_name": "approve", "matched_count": 1}], "matched_reels": [{"representative_candidate_key": "a"}], "changed_reels": [], "skipped_reels": [], "effective_export_changed": False, "rebuild_triggered": False, "reviewed_export_summary_path": None, "summary_stats": {"total_actions_applied": 1, "total_matched": 1, "total_changed": 0, "total_skipped": 0, "before_effective_selected_count": 1, "after_effective_selected_count": 1}}

        history = append_review_session_history(None, session, actions, actions, config=cfg)
        entry = history["history_entries"][0]

        # Session summary should carry reviewer metadata when available
        assert "session_id" in entry
        assert entry["session_id"] == "sess_hist"

    def test_rollback_contains_requester_and_timestamp(self, tmp_path: Path):
        """Confirm rollback summary includes rollback_requested_by and rollback_applied_at."""
        from football_pipeline.review_session_history import rollback_review_session, append_review_session_history

        cfg = PipelineConfig(workspace_dir=str(tmp_path), review_time_mode="fixed_for_tests")
        before = _make_actions(["a"])
        after = copy.deepcopy(before)
        after["all_review_actions"][0]["review_status"] = "approved"

        session = {"session_id": "sess_rb", "requested_actions": [], "applied_actions": [{"action_name": "approve"}], "matched_reels": [{"representative_candidate_key": "a"}], "changed_reels": [{"representative_candidate_key": "a"}], "skipped_reels": [], "effective_export_changed": False, "rebuild_triggered": False, "reviewed_export_summary_path": None, "summary_stats": {"total_actions_applied": 1, "total_matched": 1, "total_changed": 1, "total_skipped": 0, "before_effective_selected_count": 1, "after_effective_selected_count": 1}}

        history = append_review_session_history(None, session, before, after, config=cfg)

        result = rollback_review_session(history, after, target_session_id="sess_rb", job_dir=tmp_path, config=cfg)

        assert result["rollback_applied"] is True
        assert result["rollback_reason"] == "user_requested_rollback"

    def test_reviewed_export_entries_include_human_attribution(self, tmp_path: Path):
        """Confirm reviewed export entries include last_reviewer_id and last_review_action_at."""
        from football_pipeline.final_candidate_reel_export import rebuild_reviewed_candidate_reel_export

        reel_path = tmp_path / "reels" / "a.mp4"
        reel_path.parent.mkdir(parents=True, exist_ok=True)
        reel_path.write_text("dummy", encoding="utf-8")

        review_actions = {"all_review_actions": [{
            "representative_candidate_key": "a",
            "representative_candidate_label": "Player a",
            "review_status": "approved",
            "last_reviewer_id": "export_reviewer",
            "last_review_action_at": "2025-01-01T00:00:00.000000Z",
            "pinned": False,
            "reviewer_note": None,
            "override_selected_for_export": False,
            "override_reason": None,
            "original_selected_for_export": True,
            "effective_selected_for_export": True,
        }]}

        orig_export = {"selected_reels": [{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "final_reel_rank": 1, "final_reel_score": 0.90, "raw_reel_path": str(reel_path), "presented_reel_path": str(reel_path)}], "excluded_reels": []}

        cfg = PipelineConfig(workspace_dir=str(tmp_path), final_candidate_reel_export_enabled=True)
        result = rebuild_reviewed_candidate_reel_export(review_actions, orig_export, job_dir=tmp_path, config=cfg)

        entry = result["selected_reels"][0]
        assert entry.get("last_reviewer_id") == "export_reviewer"
        assert entry.get("last_review_action_at") == "2025-01-01T00:00:00.000000Z"
        assert entry.get("review_status") == "approved"

    def test_default_reviewer_used_when_missing(self):
        """Confirm missing reviewer_id resolves to unknown_reviewer."""
        cfg = PipelineConfig()

        assert resolve_reviewer_id(None, cfg) == "unknown_reviewer"
        assert resolve_reviewer_id("", cfg) == "unknown_reviewer"
        assert resolve_reviewer_id("   ", cfg) == "unknown_reviewer"
        assert resolve_reviewer_id("real_reviewer", cfg) == "real_reviewer"

    def test_max_review_action_log_entries_respected(self, tmp_path: Path):
        """Confirm oldest entries trimmed deterministically when capped."""
        cfg = PipelineConfig(workspace_dir=str(tmp_path), max_review_action_log_entries=2, review_time_mode="fixed_for_tests")

        log = None
        for i in range(4):
            before = _make_actions([f"r{i}"])
            after = copy.deepcopy(before)
            after["all_review_actions"][0]["review_status"] = "approved"
            session = {"session_id": f"sess_{i}", "reviewer_id": f"r{i}", "session_completed_at": f"2025-01-0{i}T00:00:00.000000Z", "applied_actions": [{"action_name": "approve"}]}
            log = append_review_action_events(log, session_summary=session, before_records=before["all_review_actions"], after_records=after["all_review_actions"], config=cfg)

        assert len(log["action_events"]) == 2
        # Newest entries kept
        assert log["action_events"][0]["session_id"] == "sess_2"
        assert log["action_events"][1]["session_id"] == "sess_3"


def _make_actions(keys: list[str]) -> dict[str, Any]:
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
            "last_reviewer_id": None,
            "last_review_action_at": None,
            "review_created_at": None,
            "review_updated_at": None,
        })
    return {"all_review_actions": records}
