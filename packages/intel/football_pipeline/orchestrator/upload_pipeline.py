from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any, Callable

from football_pipeline.io import write_json
from football_pipeline.stage_contracts import UploadStageResult
from football_pipeline.utils.formatting import format_upload_limit


ALLOWED_UPLOAD_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".webm"}




def _build_upload_result(
    *,
    status: str,
    truth_source: str,
    upload_status: str,
    error_code: str | None = None,
    user_message: str | None = None,
    technical_details: str | None = None,
    saved_file_path: str | None = None,
    job_id: str | None = None,
    upload_duration_ms: int = 0,
    warnings: list[str] | None = None,
    blockers: list[str] | None = None,
    artifacts: dict[str, Any] | None = None,
    summary_path: str | None = None,
) -> UploadStageResult:
    return UploadStageResult(
        stage_name="upload",
        status=status,
        artifacts=artifacts or {},
        warnings=warnings or [],
        blockers=blockers or [],
        truth_source=truth_source,
        summary_path=summary_path,
        upload_status=upload_status,
        normalized_error_code=error_code,
        user_facing_error_message=user_message,
        technical_error_details=technical_details,
        saved_file_path=saved_file_path,
        job_id=job_id,
        upload_duration_ms=upload_duration_ms,
    )


async def run_upload_pipeline(
    *,
    video: Any,
    config: Any,
    jobs_store: dict[str, dict[str, Any]],
    create_job_record: Callable[[str, str, str, str | None], dict[str, Any]],
    kickoff_pipeline: Callable[[str, str, str | None], Any] | None = None,
    query: str | None = None,
) -> UploadStageResult:
    start_time = time.perf_counter()
    workspace_dir = Path(config.workspace_dir)
    uploads_dir = workspace_dir / "uploads"
    summary_path = workspace_dir / "upload_stage_summary.json"

    def finalize(result: UploadStageResult) -> UploadStageResult:
        result.summary_path = str(summary_path)
        try:
            write_json(summary_path, result.to_dict())
        except Exception:
            pass
        return result

    filename = getattr(video, "filename", "") or ""
    if not filename:
        return finalize(
            _build_upload_result(
                status="blocked",
                truth_source="unknown",
                upload_status="failed",
                error_code="upload_file_missing",
                user_message="No file was received. Please choose a video file and try again.",
                blockers=["upload_file_missing"],
                upload_duration_ms=int((time.perf_counter() - start_time) * 1000),
            )
        )

    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_SUFFIXES:
        return finalize(
            _build_upload_result(
                status="blocked",
                truth_source="unknown",
                upload_status="failed",
                error_code="upload_invalid_type",
                user_message="Unsupported file type. Use MP4, MOV, MKV, or AVI.",
                technical_details=f"Unsupported upload suffix: {suffix}",
                blockers=["upload_invalid_type"],
                upload_duration_ms=int((time.perf_counter() - start_time) * 1000),
            )
        )

    try:
        uploads_dir.mkdir(parents=True, exist_ok=True)
        probe_path = uploads_dir / ".write_probe"
        probe_path.write_text("ok", encoding="utf-8")
        probe_path.unlink(missing_ok=True)
    except Exception as exc:
        return finalize(
            _build_upload_result(
                status="failed",
                truth_source="unknown",
                upload_status="failed",
                error_code="upload_directory_unavailable",
                user_message="Uploads are temporarily unavailable. Please try again shortly.",
                technical_details=str(exc),
                blockers=["upload_directory_unavailable"],
                upload_duration_ms=int((time.perf_counter() - start_time) * 1000),
            )
        )

    job_id = f"job_{uuid.uuid4().hex[:8]}"
    saved_file_path = str((uploads_dir / f"{job_id}{suffix}").resolve())
    destination = Path(saved_file_path)
    bytes_written = 0
    exceeded_size_limit = False

    try:
        with destination.open("wb") as buffer:
            while True:
                chunk = await video.read(1024 * 1024)
                if not chunk:
                    break
                bytes_written += len(chunk)
                if bytes_written > int(config.max_upload_size_bytes):  # hard limit — abort immediately
                    exceeded_size_limit = True
                    break
                buffer.write(chunk)
    except Exception as exc:
        destination.unlink(missing_ok=True)
        return finalize(
            _build_upload_result(
                status="failed",
                truth_source="unknown",
                upload_status="failed",
                error_code="upload_save_failed",
                user_message="The file could not be saved. Please retry the upload.",
                technical_details=str(exc),
                blockers=["upload_save_failed"],
                upload_duration_ms=int((time.perf_counter() - start_time) * 1000),
            )
        )

    warnings = []
    soft_limit_label = format_upload_limit(int(config.soft_upload_limit_bytes))
    if bytes_written > int(config.soft_upload_limit_bytes):
        warnings.append(f"Large file detected. Files above {soft_limit_label} may process more slowly.")

    if exceeded_size_limit:
        hard_limit_label = format_upload_limit(int(config.max_upload_size_bytes))
        destination.unlink(missing_ok=True)
        return finalize(
            _build_upload_result(
                status="blocked",
                truth_source="unknown",
                upload_status="failed",
                error_code="upload_too_large",
                user_message=f"File too large. Maximum allowed is {hard_limit_label}.",
                technical_details=(
                    f"Upload exceeded max_upload_size_bytes={config.max_upload_size_bytes}"
                ),
                blockers=["upload_too_large"],
                upload_duration_ms=int((time.perf_counter() - start_time) * 1000),
            )
        )

    try:
        job_record = create_job_record(job_id, filename, saved_file_path, query)
        jobs_store[job_id] = job_record
    except Exception as exc:
        destination.unlink(missing_ok=True)
        return finalize(
            _build_upload_result(
                status="failed",
                truth_source="real",
                upload_status="failed",
                error_code="upload_job_creation_failed",
                user_message="The file was received, but the job could not be created.",
                technical_details=str(exc),
                saved_file_path=saved_file_path,
                blockers=["upload_job_creation_failed"],
                upload_duration_ms=int((time.perf_counter() - start_time) * 1000),
            )
        )

    if bool(getattr(config, "auto_kickoff_after_upload_enabled", True)) and kickoff_pipeline is not None:
        try:
            kickoff_pipeline(job_id, saved_file_path, query)
        except Exception as exc:
            jobs_store[job_id]["status"] = "failed"
            jobs_store[job_id]["blockers"] = [str(exc)]
            return finalize(
                _build_upload_result(
                    status="failed",
                    truth_source="real",
                    upload_status="failed",
                    error_code="upload_pipeline_kickoff_failed",
                    user_message="The upload finished, but the pipeline could not start.",
                    technical_details=str(exc),
                    saved_file_path=saved_file_path,
                    job_id=job_id,
                    blockers=["upload_pipeline_kickoff_failed"],
                    upload_duration_ms=int((time.perf_counter() - start_time) * 1000),
                )
            )

    return finalize(
        _build_upload_result(
            status="completed",
            truth_source="real",
            upload_status="completed",
            saved_file_path=saved_file_path,
            job_id=job_id,
            warnings=warnings,
            upload_duration_ms=int((time.perf_counter() - start_time) * 1000),
            artifacts={
                "bytes_written": bytes_written,
                "content_type": getattr(video, "content_type", None),
            },
        )
    )
