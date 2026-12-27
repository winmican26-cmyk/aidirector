from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


VALID_STAGE_STATUSES = {
    "pending",
    "processing",
    "completed",
    "completed_with_warnings",
    "blocked",
    "failed",
    "skipped",
}

VALID_TRUTH_SOURCES = {"real", "fallback", "synthetic", "reconstructed", "unknown"}


@dataclass
class BaseStageResult:
    stage_name: str
    status: str
    artifacts: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    truth_source: str = "unknown"
    summary_path: str | None = None

    def validate(self) -> None:
        if not self.stage_name:
            raise ValueError("stage_name is required")
        if self.status not in VALID_STAGE_STATUSES:
            raise ValueError(f"Unsupported stage status: {self.status}")
        if self.truth_source not in VALID_TRUTH_SOURCES:
            raise ValueError(f"Unsupported truth_source: {self.truth_source}")
        if not isinstance(self.artifacts, dict):
            raise ValueError("artifacts must be a dict")
        if not isinstance(self.warnings, list):
            raise ValueError("warnings must be a list")
        if not isinstance(self.blockers, list):
            raise ValueError("blockers must be a list")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        payload = asdict(self)
        if self.summary_path is not None:
            payload["summary_path"] = str(self.summary_path)
        return payload


@dataclass
class UploadStageResult(BaseStageResult):
    upload_status: str = "failed"
    normalized_error_code: str | None = None
    user_facing_error_message: str | None = None
    technical_error_details: str | None = None
    saved_file_path: str | None = None
    job_id: str | None = None
    upload_duration_ms: int = 0

    def validate(self) -> None:
        super().validate()
        if not self.upload_status:
            raise ValueError("upload_status is required")
        if self.upload_duration_ms < 0:
            raise ValueError("upload_duration_ms must be >= 0")


@dataclass
class CandidateStageResult(BaseStageResult):
    packaged_events: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ReviewStageResult(BaseStageResult):
    review_entries: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class RenderStageResult(BaseStageResult):
    output_files: list[str] = field(default_factory=list)
    rendered_clip_count: int = 0


@dataclass
class PublishingStageResult(BaseStageResult):
    publish_ready_count: int = 0


@dataclass
class DistributionStageResult(BaseStageResult):
    distribution_entries: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class LongFormStageResult(BaseStageResult):
    variant_outputs: list[dict[str, Any]] = field(default_factory=list)


def normalize_summary_path(path: str | Path | None) -> str | None:
    if path is None:
        return None
    return str(path)


def build_stage_contract_summary(stage_results: list[BaseStageResult]) -> dict[str, Any]:
    ordered = [stage_result.to_dict() for stage_result in stage_results]
    return {
        "stage_order": [item["stage_name"] for item in ordered],
        "stage_results": ordered,
        "stage_statuses": {item["stage_name"]: item["status"] for item in ordered},
        "stage_truth_sources": {item["stage_name"]: item["truth_source"] for item in ordered},
        "blocked_stages": [item["stage_name"] for item in ordered if item.get("status") == "blocked"],
        "failed_stages": [item["stage_name"] for item in ordered if item.get("status") == "failed"],
    }
