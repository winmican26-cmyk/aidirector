"""
Batch 96: Reviewer Inbox, Saved Filters, and Personalized Review Worklists Tests

Tests that:
- Reviewer inbox generates full worklist
- claimed_by_me bucket prioritized
- assigned_to_others hidden by default
- new_candidates bucket detected
- material_changes bucket detected
- Saved filters can be created, updated, deleted, loaded
- Default filter uniqueness works
- Filter criteria (assigned_to_me_only, unassigned_only, expired_claims_only) work
- Badge/confidence filtering works
- Filtered worklist uses default filter
- Reviewer stats are correct
- Deterministic ordering preserved
- Artifacts written correctly
- Backward compat when inbox disabled
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.reviewer_inbox import (
    build_reviewer_inbox,
    load_review_saved_filters,
    save_review_filter,
    delete_review_filter,
    apply_review_filter,
    bucket_reviewer_worklist,
    compute_reviewer_inbox_stats,
    get_reviewer_default_filter,
)
from football_pipeline.review_actions import build_review_actions_summary
from football_pipeline.review_queue import build_review_queue
from football_pipeline.review_assignment import initialize_assignment_fields, apply_assignment_action


def _make_surface(keys: list[str]) -> dict[str, Any]:
    entries = []
    for i, key in enumerate(keys):
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": i == 0,
            "final_reel_rank": i + 1,
            "final_reel_score": 0.9 - i * 0.1,
            "refined_candidate_confidence": 0.9 - i * 0.1,
            "concise_decision_rationale": f"Rationale for {key}.",
            "presented_reel_path": f"/path/{key}_presented.mp4",
            "final_export_path": f"/path/{key}_export.mp4" if i == 0 else None,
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


class TestBatch96ReviewerInboxAndSavedFilters:
    """Test reviewer inbox, saved filters, and personalized worklists."""

    def test_reviewer_inbox_generates_full_worklist(self):
        """Confirm inbox contains entries with expected structure."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_soft_lock_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b", "c"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b", "c"])

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        assert len(inbox["full_worklist"]) == 3
        entry = inbox["full_worklist"][0]
        assert "representative_candidate_key" in entry
        assert "representative_candidate_label" in entry
        assert "review_status" in entry
        assert "selected_for_export" in entry
        assert "effective_selected_for_export" in entry
        assert "final_reel_rank" in entry
        assert "refined_candidate_confidence" in entry
        assert "review_priority" in entry
        assert "queue_priority" in entry
        assert "review_badges" in entry
        assert "assigned_reviewer_id" in entry
        assert "assignment_status" in entry
        assert "assignment_is_active" in entry
        assert "assignment_is_expired" in entry
        assert "assignment_owned_by_current_reviewer" in entry
        assert "changed_since_last_run" in entry
        assert "delta_reasons" in entry
        assert "presented_reel_path" in entry
        assert "final_export_path" in entry
        assert "concise_decision_rationale" in entry
        assert "last_reviewer_id" in entry
        assert "last_review_action_at" in entry
        assert "last_touched_by_current_reviewer" in entry

    def test_claimed_by_me_bucket_prioritized(self):
        """Confirm items assigned to current reviewer surface correctly."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_soft_lock_enabled=True,
            review_soft_lock_duration_minutes=30,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b"], cfg)
        records = actions["all_review_actions"]

        # R1 claims "a".
        a_rec = [r for r in records if r["representative_candidate_key"] == "a"][0]
        claim = apply_assignment_action(
            a_rec, action_name="claim_for_review", reviewer_id="r1",
            now_value="2025-01-01T00:00:00.000000Z", config=cfg,
        )
        for i, r in enumerate(records):
            if r["representative_candidate_key"] == "a":
                records[i] = claim["record"]

        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b"])

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        # Bucket "a" into claimed_by_me.
        buckets = inbox["bucketed_summary"]
        claimed_keys = [e["representative_candidate_key"] for e in buckets.get("claimed_by_me", [])]
        assert "a" in claimed_keys

    def test_assigned_to_others_hidden_by_default(self):
        """Confirm default filtered worklist hides them when config says so."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_soft_lock_enabled=True,
            review_soft_lock_duration_minutes=30,
            reviewer_inbox_hide_assigned_to_others_by_default=True,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b"], cfg)
        records = actions["all_review_actions"]

        # R1 claims "a", R2 claims "b".
        for i, r in enumerate(records):
            key = r["representative_candidate_key"]
            reviewer = "r1" if key == "a" else "r2"
            claim = apply_assignment_action(
                r, action_name="claim_for_review", reviewer_id=reviewer,
                now_value="2025-01-01T00:00:00.000000Z", config=cfg,
            )
            records[i] = claim["record"]

        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b"])

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        # Filtered worklist should NOT include "b" (claimed by r2).
        filtered_keys = [e["representative_candidate_key"] for e in inbox["filtered_worklist"]]
        assert "b" not in filtered_keys

    def test_new_candidates_bucket_detected(self):
        """Confirm new candidates appear in correct bucket."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b", "c"], cfg)

        # Simulate "c" as newly added — only newly_added_candidate, NOT changed.
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        for entry in queue.get("all_queue_entries", []):
            if entry["representative_candidate_key"] == "c":
                entry["delta_reasons"] = ["newly_added_candidate"]
                entry["changed_since_last_run"] = False  # Not a material change

        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b", "c"])

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        new_keys = [e["representative_candidate_key"] for e in inbox["bucketed_summary"].get("new_candidates", [])]
        assert "c" in new_keys

    def test_material_changes_bucket_detected(self):
        """Confirm changed candidates appear in correct bucket."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b"], cfg)

        # Simulate "b" as material change.
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        for entry in queue.get("all_queue_entries", []):
            if entry["representative_candidate_key"] == "b":
                entry["delta_reasons"] = ["machine_decision_changed"]
                entry["changed_since_last_run"] = True

        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b"])

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        changed_keys = [e["representative_candidate_key"] for e in inbox["bucketed_summary"].get("material_changes", [])]
        assert "b" in changed_keys

    def test_saved_filter_create_and_load(self, tmp_path: Path):
        """Confirm save a filter and reload it."""
        cfg = PipelineConfig(review_saved_filters_enabled=True, review_time_mode="fixed_for_tests")

        # Save a filter.
        store = save_review_filter(
            None, reviewer_id="r1",
            filter_payload={
                "filter_id": "flt_test_1",
                "filter_name": "My High Confidence",
                "criteria": {"min_confidence": 0.70},
            },
            config=cfg,
        )

        assert len(store["filters"]) == 1
        assert store["filters"][0]["filter_id"] == "flt_test_1"
        assert store["filters"][0]["reviewer_id"] == "r1"

        # Write and reload.
        from football_pipeline.io import write_review_saved_filters, read_review_saved_filters
        write_review_saved_filters(tmp_path / "review_saved_filters.json", store)
        loaded = read_review_saved_filters(tmp_path / "review_saved_filters.json")
        assert loaded is not None
        assert len(loaded["filters"]) == 1

    def test_saved_filter_update_in_place(self):
        """Confirm same filter id updates rather than duplicates."""
        cfg = PipelineConfig(review_saved_filters_enabled=True)

        store = save_review_filter(
            None, reviewer_id="r1",
            filter_payload={"filter_id": "flt_upd", "filter_name": "Original", "criteria": {}},
            config=cfg,
        )
        assert len(store["filters"]) == 1

        store = save_review_filter(
            store, reviewer_id="r1",
            filter_payload={"filter_id": "flt_upd", "filter_name": "Updated", "criteria": {"min_confidence": 0.5}},
            config=cfg,
        )
        assert len(store["filters"]) == 1
        assert store["filters"][0]["filter_name"] == "Updated"

    def test_saved_filter_delete(self):
        """Confirm delete works cleanly."""
        cfg = PipelineConfig(review_saved_filters_enabled=True)

        store = save_review_filter(
            None, reviewer_id="r1",
            filter_payload={"filter_id": "flt_del", "filter_name": "ToDelete", "criteria": {}},
            config=cfg,
        )
        assert len(store["filters"]) == 1

        store = delete_review_filter(store, reviewer_id="r1", filter_id="flt_del", config=cfg)
        assert len(store["filters"]) == 0

    def test_default_filter_unique_per_reviewer(self):
        """Confirm setting one default clears other defaults for same reviewer."""
        cfg = PipelineConfig(review_saved_filters_enabled=True)

        store = save_review_filter(
            None, reviewer_id="r1",
            filter_payload={"filter_id": "flt_a", "filter_name": "A", "criteria": {}, "is_default": True},
            config=cfg,
        )
        assert store["filters"][0]["is_default"] is True

        store = save_review_filter(
            store, reviewer_id="r1",
            filter_payload={"filter_id": "flt_b", "filter_name": "B", "criteria": {}, "is_default": True},
            config=cfg,
        )
        # flt_a should no longer be default.
        for f in store["filters"]:
            if f["filter_id"] == "flt_a":
                assert f["is_default"] is False
            if f["filter_id"] == "flt_b":
                assert f["is_default"] is True

    def test_apply_filter_assigned_to_me_only(self):
        """Confirm filter returns only claimed-by-me entries."""
        entries = [
            {"representative_candidate_key": "a", "assignment_owned_by_current_reviewer": True, "review_status": "unreviewed", "refined_candidate_confidence": 0.8, "final_reel_rank": 1, "review_badges": ["claimed_by_me"], "assignment_is_active": True},
            {"representative_candidate_key": "b", "assignment_owned_by_current_reviewer": False, "review_status": "unreviewed", "refined_candidate_confidence": 0.7, "final_reel_rank": 2, "review_badges": ["claimed_by_other"], "assignment_is_active": True},
            {"representative_candidate_key": "c", "assignment_owned_by_current_reviewer": None, "review_status": "unreviewed", "refined_candidate_confidence": 0.6, "final_reel_rank": 3, "review_badges": ["unreviewed"], "assignment_is_active": False},
        ]

        result = apply_review_filter(entries, {"assigned_to_me_only": True})
        assert len(result) == 1
        assert result[0]["representative_candidate_key"] == "a"

    def test_apply_filter_unassigned_only(self):
        """Confirm filter returns only unassigned entries."""
        entries = [
            {"representative_candidate_key": "a", "assigned_reviewer_id": "r1", "review_status": "unreviewed", "refined_candidate_confidence": 0.8, "final_reel_rank": 1, "review_badges": ["unreviewed"]},
            {"representative_candidate_key": "b", "assigned_reviewer_id": None, "review_status": "unreviewed", "refined_candidate_confidence": 0.7, "final_reel_rank": 2, "review_badges": ["unreviewed"]},
        ]

        result = apply_review_filter(entries, {"unassigned_only": True})
        assert len(result) == 1
        assert result[0]["representative_candidate_key"] == "b"

    def test_apply_filter_expired_claims_only(self):
        """Confirm filter returns only expired claims."""
        entries = [
            {"representative_candidate_key": "a", "assignment_is_expired": True, "review_status": "unreviewed", "refined_candidate_confidence": 0.8, "final_reel_rank": 1, "review_badges": ["expired_claim"]},
            {"representative_candidate_key": "b", "assignment_is_expired": False, "review_status": "unreviewed", "refined_candidate_confidence": 0.7, "final_reel_rank": 2, "review_badges": ["unreviewed"]},
        ]

        result = apply_review_filter(entries, {"expired_claims_only": True})
        assert len(result) == 1
        assert result[0]["representative_candidate_key"] == "a"

    def test_apply_filter_badges_and_confidence(self):
        """Confirm badge/confidence criteria both work."""
        entries = [
            {"representative_candidate_key": "a", "review_badges": ["high_confidence", "claimed_by_me"], "refined_candidate_confidence": 0.85, "final_reel_rank": 1, "review_status": "unreviewed"},
            {"representative_candidate_key": "b", "review_badges": ["low_confidence"], "refined_candidate_confidence": 0.30, "final_reel_rank": 2, "review_status": "unreviewed"},
            {"representative_candidate_key": "c", "review_badges": ["high_confidence"], "refined_candidate_confidence": 0.80, "final_reel_rank": 3, "review_status": "unreviewed"},
        ]

        # Filter: has high_confidence badge AND min_confidence 0.80.
        result = apply_review_filter(entries, {"has_badges_any": ["high_confidence"], "min_confidence": 0.80})
        assert len(result) == 2
        keys = [e["representative_candidate_key"] for e in result]
        assert "a" in keys
        assert "c" in keys

    def test_filtered_worklist_uses_default_filter(self):
        """Confirm reviewer default filter is applied automatically."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_soft_lock_enabled=True,
            review_soft_lock_duration_minutes=30,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b", "c"], cfg)
        records = actions["all_review_actions"]

        # R1 claims "a" and "b", "c" unassigned.
        for i, r in enumerate(records):
            key = r["representative_candidate_key"]
            if key in ("a", "b"):
                claim = apply_assignment_action(
                    r, action_name="claim_for_review", reviewer_id="r1",
                    now_value="2025-01-01T00:00:00.000000Z", config=cfg,
                )
                records[i] = claim["record"]

        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b", "c"])

        # Create a default filter: assigned_to_me_only.
        saved_filters = save_review_filter(
            None, reviewer_id="r1",
            filter_payload={
                "filter_id": "flt_default",
                "filter_name": "My Claims",
                "criteria": {"assigned_to_me_only": True},
                "is_default": True,
            },
            config=cfg,
        )

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", saved_filters=saved_filters, config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        # Filtered worklist should only have "a" and "b".
        filtered_keys = [e["representative_candidate_key"] for e in inbox["filtered_worklist"]]
        assert "a" in filtered_keys
        assert "b" in filtered_keys
        assert "c" not in filtered_keys
        assert inbox["default_filter_id"] == "flt_default"

    def test_reviewer_stats_are_correct(self):
        """Confirm stats match visible entries and buckets."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_soft_lock_enabled=True,
            review_soft_lock_duration_minutes=30,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b", "c"], cfg)
        records = actions["all_review_actions"]

        # R1 claims "a".
        a_rec = [r for r in records if r["representative_candidate_key"] == "a"][0]
        claim = apply_assignment_action(
            a_rec, action_name="claim_for_review", reviewer_id="r1",
            now_value="2025-01-01T00:00:00.000000Z", config=cfg,
        )
        for i, r in enumerate(records):
            if r["representative_candidate_key"] == "a":
                records[i] = claim["record"]

        queue = _make_queue(actions, cfg, reviewer_id="r1")
        # Make "b" unclaimed_needing_review: not new, not changed, unreviewed, unassigned.
        for entry in queue.get("all_queue_entries", []):
            if entry["representative_candidate_key"] == "b":
                entry["delta_reasons"] = []
                entry["changed_since_last_run"] = False

        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b", "c"])

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        stats = inbox["summary_stats"]
        assert stats["total_visible"] == 3
        assert stats["total_claimed_by_me"] == 1
        # "b" should be in unclaimed_needing_review.
        assert stats["total_unclaimed_needing_review"] >= 1

    def test_deterministic_ordering_of_inbox(self):
        """Confirm same inputs produce same full/filtered ordering."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b", "c"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b", "c"])

        inbox1 = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )
        inbox2 = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        keys1 = [e["representative_candidate_key"] for e in inbox1["full_worklist"]]
        keys2 = [e["representative_candidate_key"] for e in inbox2["full_worklist"]]
        assert keys1 == keys2

    def test_saved_filters_artifact_written(self, tmp_path: Path):
        """Confirm review_saved_filters.json written correctly."""
        cfg = PipelineConfig(review_saved_filters_enabled=True, review_time_mode="fixed_for_tests")

        store = save_review_filter(
            None, reviewer_id="r1",
            filter_payload={"filter_id": "flt_artifact", "filter_name": "Test", "criteria": {}, "is_default": True},
            config=cfg,
        )

        from football_pipeline.io import write_review_saved_filters
        write_review_saved_filters(tmp_path / "review_saved_filters.json", store)

        assert (tmp_path / "review_saved_filters.json").exists()
        data = json.loads((tmp_path / "review_saved_filters.json").read_text(encoding="utf-8"))
        assert "filters" in data
        assert len(data["filters"]) == 1

    def test_reviewer_inbox_summary_written(self, tmp_path: Path):
        """Confirm reviewer_inbox_summary.json written correctly."""
        cfg = PipelineConfig(
            reviewer_inbox_enabled=True,
            review_assignment_enabled=True,
            review_time_mode="fixed_for_tests",
        )
        actions = _make_actions(["a", "b"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")
        surface = _make_surface(["a", "b"])

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
            now_value="2025-01-01T00:00:00.000000Z",
        )

        from football_pipeline.io import write_reviewer_inbox_summary
        write_reviewer_inbox_summary(tmp_path / "reviewer_inbox_summary.json", inbox)

        assert (tmp_path / "reviewer_inbox_summary.json").exists()
        data = json.loads((tmp_path / "reviewer_inbox_summary.json").read_text(encoding="utf-8"))
        assert data["reviewer_id"] == "r1"
        assert "full_worklist" in data
        assert "filtered_worklist" in data
        assert "bucketed_summary" in data
        assert "summary_stats" in data

    def test_backward_compat_when_inbox_disabled(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(reviewer_inbox_enabled=False)
        surface = _make_surface(["a"])
        actions = _make_actions(["a"], cfg)
        queue = _make_queue(actions, cfg, reviewer_id="r1")
        assignment = _make_assignment_summary(actions, cfg, reviewer_id="r1")

        inbox = build_reviewer_inbox(
            surface, actions, assignment, queue,
            reviewer_id="r1", config=cfg,
        )

        assert len(inbox["blockers"]) > 0
        assert inbox["blockers"][0]["reason"] == "reviewer_inbox_disabled"
        assert inbox["full_worklist"] == []
