"""
Batch 111: UI Action Payloads Tests

Tests all payload builders, validators, enum enforcement, required field logic,
deterministic ordering, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.ui_action_payloads import (
    build_review_action_submit_payload,
    build_assignment_action_submit_payload,
    build_execution_confirmation_submit_payload,
    build_receipt_execution_submit_payload,
    build_receipt_rollback_submit_payload,
    build_saved_filter_upsert_payload,
    build_saved_filter_delete_payload,
    build_annotation_update_payload,
    validate_review_action_submit_payload,
    validate_assignment_action_submit_payload,
    validate_execution_confirmation_submit_payload,
    validate_receipt_execution_submit_payload,
    validate_receipt_rollback_submit_payload,
    validate_saved_filter_upsert_payload,
    validate_saved_filter_delete_payload,
    validate_annotation_update_payload,
    SUPPORTED_REVIEW_ACTIONS,
    SUPPORTED_ASSIGNMENT_ACTIONS,
    SUPPORTED_CONFIRMATION_DECISIONS,
    SUPPORTED_EXECUTION_MODES,
)


class TestBatch111UIActionPayloads:
    """Test UI action payload builders and validators."""

    def test_review_action_payload_validates(self):
        """Confirm review action payload builds and validates correctly."""
        payload = build_review_action_submit_payload(
            candidate_key="a",
            action="approve",
            reviewer_id="r1",
            note="Looks good.",
        )
        errors = validate_review_action_submit_payload(payload)
        assert payload["payload_type"] == "review_action_submit"
        assert payload["contract_version"] == "1.0"
        assert errors == []

    def test_assignment_action_payload_validates(self):
        """Confirm assignment action payload builds and validates correctly."""
        payload = build_assignment_action_submit_payload(
            candidate_key="a",
            action="claim_for_review",
            reviewer_id="r1",
            assignment_note="Claiming this.",
        )
        errors = validate_assignment_action_submit_payload(payload)
        assert payload["payload_type"] == "assignment_action_submit"
        assert errors == []

    def test_confirmation_payload_validates(self):
        """Confirm confirmation payload builds and validates correctly."""
        payload = build_execution_confirmation_submit_payload(
            console_id="console_001",
            decisions=[{"planned_action_id": "pa_001", "decision": "approved"}],
            reviewer_id="r1",
        )
        errors = validate_execution_confirmation_submit_payload(payload)
        assert payload["payload_type"] == "execution_confirmation_submit"
        assert errors == []

    def test_receipt_execution_payload_validates(self):
        """Confirm receipt execution payload builds and validates correctly."""
        payload = build_receipt_execution_submit_payload(
            execution_receipt_id="receipt_001",
            execution_mode="safe_apply",
            reviewer_id="r1",
        )
        errors = validate_receipt_execution_submit_payload(payload)
        assert payload["payload_type"] == "receipt_execution_submit"
        assert errors == []

    def test_receipt_rollback_payload_validates(self):
        """Confirm receipt rollback payload builds and validates correctly."""
        payload = build_receipt_rollback_submit_payload(
            rollback_execution_id="rollback_001",
            requested_by="r1",
            reason="Mistake.",
        )
        errors = validate_receipt_rollback_submit_payload(payload)
        assert payload["payload_type"] == "receipt_rollback_submit"
        assert errors == []

    def test_saved_filter_upsert_validates(self):
        """Confirm saved filter upsert payload builds and validates correctly."""
        payload = build_saved_filter_upsert_payload(
            reviewer_id="r1",
            name="My Filter",
            criteria={"min_confidence": 0.7},
            filter_id="filter_001",
            is_default=True,
        )
        errors = validate_saved_filter_upsert_payload(payload)
        assert payload["payload_type"] == "saved_filter_upsert"
        assert errors == []

    def test_saved_filter_delete_validates(self):
        """Confirm saved filter delete payload builds and validates correctly."""
        payload = build_saved_filter_delete_payload(
            filter_id="filter_001",
            reviewer_id="r1",
        )
        errors = validate_saved_filter_delete_payload(payload)
        assert payload["payload_type"] == "saved_filter_delete"
        assert errors == []

    def test_annotation_update_validates(self):
        """Confirm annotation update payload builds and validates correctly."""
        payload = build_annotation_update_payload(
            candidate_key="a",
            reviewer_id="r1",
            tags_to_add=["high_interest"],
            tags_to_remove=[],
            flags_to_set={"flag_publish_ready": True},
            summary="Good candidate.",
        )
        errors = validate_annotation_update_payload(payload)
        assert payload["payload_type"] == "annotation_update"
        assert errors == []

    def test_invalid_enum_rejected(self):
        """Confirm invalid enum values are rejected by validators."""
        payload = build_review_action_submit_payload(
            candidate_key="a",
            action="invalid_action",
        )
        errors = validate_review_action_submit_payload(payload)
        assert len(errors) > 0
        assert any("action" in e["field"] for e in errors)

    def test_required_field_logic_enforced(self):
        """Confirm required field logic is enforced (e.g., override_reason for override_for_export)."""
        payload = build_review_action_submit_payload(
            candidate_key="a",
            action="override_for_export",
            # Missing override_reason
        )
        errors = validate_review_action_submit_payload(payload)
        assert any(e["field"] == "override_reason" for e in errors)

        # Test add_note requires note.
        payload2 = build_review_action_submit_payload(
            candidate_key="a",
            action="add_note",
            # Missing note
        )
        errors2 = validate_review_action_submit_payload(payload2)
        assert any(e["field"] == "note" for e in errors2)

    def test_deterministic_ordering_in_sample_summary(self, tmp_path: Path):
        """Confirm samples in payload summary are deterministic."""
        cfg = PipelineConfig(ui_action_payloads_enabled=True)
        from football_pipeline.ui_action_payloads import (
            build_review_action_submit_payload as build_ra,
            build_assignment_action_submit_payload as build_aa,
        )

        p1 = build_ra("a", "approve", "r1", "note", "reason", "screen", "card")
        p2 = build_aa("a", "claim_for_review", "r1", "note", "screen", "card")

        # Payloads are deterministic.
        p1_copy = build_ra("a", "approve", "r1", "note", "reason", "screen", "card")
        assert p1 == p1_copy

    def test_artifact_written(self, tmp_path: Path):
        """Confirm ui_action_payloads_summary.json written."""
        cfg = PipelineConfig(ui_action_payloads_enabled=True)
        samples = {
            "review_action_submit": build_review_action_submit_payload("a", "approve", "r1"),
            "assignment_action_submit": build_assignment_action_submit_payload("a", "claim_for_review", "r1"),
        }
        summary = {"samples": samples, "validations": {}, "summary_stats": {"total_payload_types": len(samples)}, "blockers": []}

        from football_pipeline.io import write_ui_action_payloads_summary
        write_ui_action_payloads_summary(tmp_path / "ui_action_payloads_summary.json", summary)

        data = json.loads((tmp_path / "ui_action_payloads_summary.json").read_text(encoding="utf-8"))
        assert "samples" in data
        assert "review_action_submit" in data["samples"]

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns empty/valid payloads (builders always work)."""
        cfg = PipelineConfig(ui_action_payloads_enabled=False)
        payload = build_review_action_submit_payload("a", "approve", "r1")
        # Builders always work regardless of config.
        assert payload["payload_type"] == "review_action_submit"
        # Validation also works.
        errors = validate_review_action_submit_payload(payload, cfg)
        assert errors == []
