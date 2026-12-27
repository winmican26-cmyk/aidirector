from __future__ import annotations

import pytest

from football_pipeline.job_state_machine import (
    JOB_STATUSES,
    STAGE_STATUSES,
    assert_valid_job_transition,
    validate_job_status,
    validate_stage_status,
)


def test_job_statuses_are_exact():
    assert JOB_STATUSES == {
        "queued",
        "running",
        "completed",
        "completed_with_warnings",
        "failed",
        "blocked",
        "cancelled",
        "recoverable_interrupted",
    }


def test_stage_statuses_are_exact():
    assert STAGE_STATUSES == {
        "not_started",
        "running",
        "completed",
        "completed_with_warnings",
        "failed",
        "blocked",
        "skipped",
    }


def test_validate_job_status_accepts_supported_value():
    assert validate_job_status("queued") == "queued"


def test_validate_job_status_rejects_unsupported_value():
    with pytest.raises(ValueError):
        validate_job_status("processing")


def test_validate_stage_status_accepts_supported_value():
    assert validate_stage_status("running") == "running"


def test_validate_stage_status_rejects_unsupported_value():
    with pytest.raises(ValueError):
        validate_stage_status("done")


def test_transition_queued_to_running_is_valid():
    assert_valid_job_transition("queued", "running")


def test_transition_running_to_completed_is_valid():
    assert_valid_job_transition("running", "completed")


def test_transition_running_to_completed_with_warnings_is_valid():
    assert_valid_job_transition("running", "completed_with_warnings")


def test_transition_running_to_failed_is_valid():
    assert_valid_job_transition("running", "failed")


def test_transition_running_to_recoverable_interrupted_is_valid():
    assert_valid_job_transition("running", "recoverable_interrupted")


def test_transition_failed_to_queued_is_valid():
    assert_valid_job_transition("failed", "queued")


def test_transition_recoverable_interrupted_to_queued_is_valid():
    assert_valid_job_transition("recoverable_interrupted", "queued")


def test_transition_completed_to_running_is_invalid():
    with pytest.raises(ValueError):
        assert_valid_job_transition("completed", "running")


def test_transition_blocked_to_queued_is_invalid():
    with pytest.raises(ValueError):
        assert_valid_job_transition("blocked", "queued")


def test_transition_cancelled_to_queued_is_invalid():
    with pytest.raises(ValueError):
        assert_valid_job_transition("cancelled", "queued")
