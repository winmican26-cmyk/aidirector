from __future__ import annotations

import json as _json
import logging
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("omegaclips.job_runner")

from .io import write_job_execution_trace
from .job_state_machine import JobExecutionTrace, StageCheckpoint
from .job_store import JobStore, utc_now_iso


def _map_final_status(summary: dict[str, Any]) -> str:
    status = str(summary.get("status") or "failed")
    warnings = list(summary.get("warnings", []) or [])
    if status == "complete":
        return "completed_with_warnings" if warnings else "completed"
    if status == "blocked":
        return "blocked"
    return "failed"


class DurableJobRunner:
    def __init__(
        self,
        *,
        job_store: JobStore,
        config: Any,
        job_executor: Callable[..., dict[str, Any]],
    ) -> None:
        self.job_store = job_store
        self.config = config
        self.job_executor = job_executor
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        if any(t.is_alive() for t in self._threads):
            return
        self._threads.clear()
        self._stop_event.clear()
        worker_count = max(1, int(getattr(self.config, "job_worker_count", 1)))
        for i in range(worker_count):
            t = threading.Thread(
                target=self._worker_loop,
                name=f"job-worker-{i}",
                daemon=True,
            )
            t.start()
            self._threads.append(t)
        logger.info("DurableJobRunner started with %d worker(s)", worker_count)

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        self._wake_event.set()
        for t in self._threads:
            t.join(timeout=timeout)
        self._threads.clear()

    def wake(self) -> None:
        self._wake_event.set()

    def retry_job(self, job_id: str, *, reason: str | None = None) -> dict[str, Any]:
        job = self.job_store.get_job(job_id)
        if job is None:
            raise KeyError(f"Unknown job: {job_id}")
        if job.status not in {"failed", "recoverable_interrupted"}:
            raise ValueError("Only failed or recoverable_interrupted jobs can be retried")
        if job.retry_count >= int(self.config.job_retry_limit):
            raise ValueError("Retry limit exceeded")
        if not bool(self.config.allow_whole_job_retry):
            raise ValueError("Whole-job retry is disabled")
        retried = self.job_store.retry_job(job_id, reason=reason)
        self.wake()
        return {"job_id": retried.job_id, "status": retried.status, "retry_count": retried.retry_count}

    def run_once(self) -> bool:
        job = self.job_store.claim_next_queued_job()
        if job is None:
            return False
        self._process_job(job.job_id)
        return True

    def _worker_loop(self) -> None:
        poll_interval = float(self.config.job_poll_interval_sec)
        while not self._stop_event.is_set():
            processed = self.run_once()
            if processed:
                continue
            self._wake_event.wait(timeout=poll_interval)
            self._wake_event.clear()

    def _stage_observer(self, job_id: str, stage_name: str, stage_status: str, payload: dict[str, Any]) -> None:
        job = self.job_store.get_job(job_id)
        if job is None:
            return
        attempt_number = job.retry_count + 1
        checkpoint = StageCheckpoint(
            stage_name=stage_name,
            stage_status=stage_status,
            started_at=payload.get("started_at"),
            finished_at=payload.get("finished_at"),
            summary_path=payload.get("summary_path"),
            truth_source=payload.get("truth_source", "unknown"),
            warnings=list(payload.get("warnings", []) or []),
            blockers=list(payload.get("blockers", []) or []),
            attempt_number=attempt_number,
        )
        self.job_store.upsert_stage_checkpoint(job_id, checkpoint)
        progress_map = {
            "candidate": 16,
            "review": 32,
            "render": 64,
            "publishing": 82,
            "distribution": 100,
        }
        progress = progress_map.get(stage_name, job.progress_percent)
        if stage_status == "running":
            self.job_store.update_job(job_id, current_stage=stage_name, progress_percent=max(job.progress_percent, progress // 2))
        else:
            artifact_key = f"{stage_name}_summary_path"
            artifact_index = dict(job.artifact_index)
            if checkpoint.summary_path:
                artifact_index[artifact_key] = checkpoint.summary_path
            self.job_store.update_job(
                job_id,
                current_stage=stage_name,
                progress_percent=max(job.progress_percent, progress),
                artifact_index=artifact_index,
            )

    def _process_job(self, job_id: str) -> None:
        job = self.job_store.get_job(job_id)
        if job is None:
            return
        self.job_store.update_job(job_id, status="running", started_at=job.started_at or utc_now_iso(), progress_percent=1)
        try:
            user_id = self.job_store.get_job_user_id(job_id)
            user_plan = self.job_store.get_user_plan(user_id) if user_id else "FREE"
            
            query = job.artifact_index.get("user_intent_query")
            summary = self.job_executor(
                job.source_file_path,
                job_id=job.job_id,
                user_plan=user_plan,
                job_dir=job.job_dir,
                query=query,
                stage_observer=lambda stage_name, stage_status, payload: self._stage_observer(
                    job.job_id,
                    stage_name,
                    stage_status,
                    payload,
                ),
            )

            final_status = _map_final_status(summary)
            self.job_store.update_job(
                job_id,
                status=final_status,
                current_stage="finished",
                progress_percent=100 if final_status.startswith("completed") else max(job.progress_percent, 82),
                finished_at=utc_now_iso(),
                truth_state=summary.get("product_safe_truth_state", "not_safe_for_claims"),
                artifact_index={
                    **(self.job_store.get_job(job_id).artifact_index if self.job_store.get_job(job_id) else {}),
                    "pipeline_summary_path": str(Path(summary.get("job_dir", "")) / "pipeline_summary.json") if summary.get("job_dir") else "",
                    "truth_source_summary_path": summary.get("truth_source_summary_path"),
                    "stage_contract_summary_path": summary.get("stage_contract_summary_path"),
                    "orchestrator_stage_trace_path": summary.get("orchestrator_stage_trace_path"),
                },
                job_dir=summary.get("job_dir"),
                output_files=list(summary.get("output_files", []) or []),
                last_error_code=None,
                last_error_message=None,
            )
            self._fire_webhook(job_id, final_status, summary)
            if self.config.persist_job_trace:
                self._write_trace(job_id, final_status)
        except Exception as exc:
            self.job_store.update_job(
                job_id,
                status="failed",
                current_stage="failed",
                finished_at=utc_now_iso(),
                last_error_code="job_runner_execution_failed",
                last_error_message=str(exc),
            )
            # Refund analysis credits — pipeline never completed, user shouldn't be charged
            try:
                if user_id:
                    from . import billing as _billing
                    refund = int(_billing.CREDIT_COSTS.get("match_analysis", 10))
                    self.job_store.add_credits(user_id, refund)
            except Exception:
                pass
            self._fire_webhook(job_id, "failed", {})
            if self.config.persist_job_trace:
                self._write_trace(job_id, "failed")

    def _fire_webhook(self, job_id: str, final_status: str, summary: dict[str, Any]) -> None:
        import os as _os
        webhook_url = (
            getattr(self.config, "job_completion_webhook_url", None)
            or _os.getenv("OMEGACLIPS_WEBHOOK_URL")
        )
        if not webhook_url:
            return
        payload = {
            "event": "job.completed",
            "job_id": job_id,
            "status": final_status,
            "clip_count": len(summary.get("output_files", []) or []),
            "truth_state": summary.get("product_safe_truth_state", "unknown"),
            "timestamp": utc_now_iso(),
        }
        try:
            data = _json.dumps(payload).encode()
            req = urllib.request.Request(
                webhook_url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5)
            logger.info("Webhook fired for job %s → %s", job_id, final_status)
        except Exception as exc:
            logger.warning("Webhook delivery failed for job %s: %s", job_id, exc)

    def _write_trace(self, job_id: str, final_status: str) -> None:
        job = self.job_store.get_job(job_id)
        if job is None:
            return
        checkpoints = self.job_store.list_stage_checkpoints(job_id, attempt_number=job.retry_count + 1)
        trace = JobExecutionTrace(
            job_id=job.job_id,
            attempt_number=job.retry_count + 1,
            stage_checkpoints=checkpoints,
            final_status=final_status,
            final_truth_state=job.truth_state,
        )
        job_dir = Path(job.job_dir) if job.job_dir else Path(job.source_file_path).parent.parent / job.job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        trace_path = job_dir / "job_execution_trace.json"
        write_job_execution_trace(
            trace_path,
            {
                "job_id": trace.job_id,
                "attempt_number": trace.attempt_number,
                "stage_checkpoints": [
                    {
                        "stage_name": checkpoint.stage_name,
                        "stage_status": checkpoint.stage_status,
                        "started_at": checkpoint.started_at,
                        "finished_at": checkpoint.finished_at,
                        "summary_path": checkpoint.summary_path,
                        "truth_source": checkpoint.truth_source,
                        "warnings": checkpoint.warnings,
                        "blockers": checkpoint.blockers,
                    }
                    for checkpoint in trace.stage_checkpoints
                ],
                "final_status": trace.final_status,
                "final_truth_state": trace.final_truth_state,
            },
        )
        artifact_index = dict(job.artifact_index)
        artifact_index["job_execution_trace_path"] = str(trace_path)
        self.job_store.update_job(job_id, artifact_index=artifact_index)
