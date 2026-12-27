"""
RG-H6: UI Truth & Control Alignment
Focused regression checks for truth mapping, retry surfacing, and honest empty-state copy.
"""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read(rel_path: str) -> str:
    return (ROOT / rel_path).read_text(encoding="utf-8")


class TestRGH6TruthControlAlignment:
    def test_job_types_include_running_and_interrupted_states(self):
        content = read("src/lib/types.ts")
        assert "recoverable_interrupted" in content
        assert "| 'running'" in content
        assert "retryable?: boolean;" in content
        assert "last_error_code?: string | null;" in content
        assert "last_error_message?: string | null;" in content

    def test_mapper_carries_truth_and_retry_fields(self):
        content = read("src/lib/mappers.ts")
        assert "normalizeJobStatus" in content
        assert "retryable: Boolean(raw.retryable)" in content
        assert "last_error_code: safeNullableStr(raw.last_error_code)" in content
        assert "last_error_message: safeNullableStr(raw.last_error_message)" in content
        assert "product_safe_truth_state" in content

    def test_job_state_helper_has_required_banner_copy(self):
        content = read("src/lib/jobState.ts")
        assert "Processing interrupted. Retry available." in content
        assert "Completed successfully" in content
        assert "Job failed:" in content
        assert "Fully Real" in content
        assert "Partial" in content
        assert "Synthetic" in content
        assert "Unknown" in content

    def test_job_page_exposes_retry_control_and_failure_details(self):
        content = read("src/app/jobs/[jobId]/page.tsx")
        assert "Retry Job" in content
        assert f"/api/jobs/${{jobId}}/retry" in content
        assert "Failure Details" in content
        assert "Current stage" in content
        assert "Truth: {truthLabel}" in content

    def test_warnings_panel_can_hide_fake_clean_state(self):
        content = read("src/components/WarningsPanel.tsx")
        assert "showEmptyState" in content
        assert "No active warnings, blockers, or suppressed items are being surfaced for this state." in content

    def test_review_and_export_pages_use_job_truth_label(self):
        review = read("src/app/jobs/[jobId]/review/page.tsx")
        export = read("src/app/jobs/[jobId]/exports/page.tsx")
        assert "formatTruthStateLabel" in review
        assert "Truth:" in review
        assert "formatTruthStateLabel" in export
        assert "Truth:" in export

    def test_distribution_empty_state_uses_honest_copy(self):
        export = read("src/app/jobs/[jobId]/exports/page.tsx")
        queue = read("src/components/DistributionQueuePanel.tsx")
        assert "No distribution plan generated for this job yet." in export
        assert "No distribution plan generated for this job yet." in queue
