from __future__ import annotations

import importlib
import asyncio
from types import SimpleNamespace
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

import server


def _local_temp_dir(name: str) -> Path:
    path = Path(".tmp_rg_b3_tests") / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_upload_is_free_and_returns_warnings(monkeypatch):
    async def fake_run_upload_pipeline(**kwargs):
        return SimpleNamespace(
            upload_status="completed",
            normalized_error_code=None,
            user_facing_error_message=None,
            technical_error_details=None,
            job_id="job_upload_free",
            saved_file_path="workspace/uploads/job_upload_free.mp4",
            artifacts={"bytes_written": 5},
            upload_duration_ms=12,
            warnings=["Large file detected (2050 MB). Processing may be slower."],
        )

    monkeypatch.setattr(
        server,
        "_load_upload_pipeline_module",
        lambda: SimpleNamespace(run_upload_pipeline=fake_run_upload_pipeline),
    )

    user_id = f"upload-proof-{uuid4().hex[:8]}@example.com"

    with TestClient(server.app) as client:
        signup = client.post("/api/auth/signup", json={"email": user_id, "password": "uploadproof123"})
        assert signup.status_code == 200
        before = client.get("/api/billing/status").json()["credits_remaining"]
        response = client.post("/api/jobs", files={"video": ("proof.mp4", b"12345", "video/mp4")})
        after = client.get("/api/billing/status").json()["credits_remaining"]

    assert response.status_code == 200
    payload = response.json()
    assert payload["warnings"] == ["Large file detected (2050 MB). Processing may be slower."]
    assert before == 20
    assert after == 20


def test_generate_highlight_deducts_credits_only_after_success(monkeypatch):
    monkeypatch.setattr(server, "_get_job_cache", lambda job_id: {"job_id": job_id})
    monkeypatch.setattr(server, "_build_job_clips", lambda job_id, job: [{"candidate_key": "cand_001"}] * 6)
    monkeypatch.setattr(
        server,
        "handle_post_generate_long_form",
        lambda **kwargs: {
            "status": "processing",
            "message": "Long-form generation started. Check job status for completion.",
            "estimated_completion_sec": 180,
            "variant": "high_impact",
        },
    )

    user_id = "proof_long_form_success_user"
    server.job_store.update_user_credits(user_id, 20)

    with TestClient(server.app) as client:
        before = client.get(f"/api/billing/status?user_id={user_id}").json()["credits_remaining"]
        response = client.post(
            "/api/jobs/job_123/generate-highlight",
            json={"query": "make me a long form highlight", "variant": "high_impact", "user_id": user_id},
        )
        after = client.get(f"/api/billing/status?user_id={user_id}").json()["credits_remaining"]

    assert response.status_code == 200
    assert response.json()["status"] == "processing"
    assert before == 20
    assert after == 15


def test_generate_highlight_does_not_deduct_credits_when_handler_blocks(monkeypatch):
    monkeypatch.setattr(server, "_get_job_cache", lambda job_id: {"job_id": job_id})
    monkeypatch.setattr(server, "_build_job_clips", lambda job_id, job: [{"candidate_key": "cand_001"}])
    monkeypatch.setattr(
        server,
        "handle_post_generate_long_form",
        lambda **kwargs: {
            "status": "blocked",
            "message": "Need at least 5 clips for long-form, but only 1 are indexed.",
        },
    )

    user_id = "proof_long_form_blocked_user"
    server.job_store.update_user_credits(user_id, 20)

    with TestClient(server.app) as client:
        before = client.get(f"/api/billing/status?user_id={user_id}").json()["credits_remaining"]
        response = client.post(
            "/api/jobs/job_123/generate-highlight",
            json={"query": "make me a long form highlight", "variant": "narrative_balanced", "user_id": user_id},
        )
        after = client.get(f"/api/billing/status?user_id={user_id}").json()["credits_remaining"]

    assert response.status_code == 403
    assert response.json()["detail"] == "Need at least 5 clips for long-form, but only 1 are indexed."
    assert before == 20
    assert after == 20


def test_long_form_pipeline_import_path_is_valid():
    module = importlib.import_module("football_pipeline.orchestrator.long_form_pipeline")
    assert hasattr(module, "run_long_form_pipeline")


def test_short_download_deducts_one_credit_only_after_file_is_resolved(monkeypatch):
    temp_dir = _local_temp_dir("short_success")
    clip_path = temp_dir / "cand_001.mp4"
    clip_path.write_bytes(b"short-proof")

    user_id = "proof_short_success_user"
    server.job_store.update_user_credits(user_id, 3)
    server.job_store.update_user_plan(user_id, "CREATOR")
    monkeypatch.setattr(server, "_get_job_cache", lambda _job_id: {"job_id": "job_short_success", "job_dir": str(temp_dir)})
    monkeypatch.setattr(server, "_resolve_downloadable_files", lambda _job: {clip_path.name: clip_path})

    with TestClient(server.app) as client:
        before = client.get(f"/api/billing/status?user_id={user_id}").json()["credits_remaining"]
        response = client.get(f"/api/jobs/job_short_success/download/{clip_path.name}?user_id={user_id}")
        after = client.get(f"/api/billing/status?user_id={user_id}").json()["credits_remaining"]

    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert before == 3
    assert after == 2


def test_short_download_blocks_when_insufficient_credits(monkeypatch):
    temp_dir = _local_temp_dir("short_blocked")
    clip_path = temp_dir / "cand_002.mp4"
    clip_path.write_bytes(b"short-proof")

    user_id = "proof_short_blocked_user"
    server.job_store.update_user_credits(user_id, 0)
    server.job_store.update_user_plan(user_id, "CREATOR")
    monkeypatch.setattr(server, "_get_job_cache", lambda _job_id: {"job_id": "job_short_blocked", "job_dir": str(temp_dir)})
    monkeypatch.setattr(server, "_resolve_downloadable_files", lambda _job: {clip_path.name: clip_path})

    with TestClient(server.app) as client:
        before = client.get(f"/api/billing/status?user_id={user_id}").json()["credits_remaining"]
        response = client.get(f"/api/jobs/job_short_blocked/download/{clip_path.name}?user_id={user_id}")
        after = client.get(f"/api/billing/status?user_id={user_id}").json()["credits_remaining"]

    assert response.status_code == 403
    assert response.json() == {
        "ok": False,
        "error_code": "usage_limit_exceeded",
        "message": "Insufficient credits for short clip. Cost: 1. Please upgrade.",
        "action": "short_clip",
        "cost": 1,
    }
    assert before == 0
    assert after == 0


def test_upload_rejection_message_never_floors_small_limit_to_zero(monkeypatch):
    upload_module = server._load_upload_pipeline_module()

    class TinyLimitConfig:
        workspace_dir = Path("workspace")
        max_upload_size_bytes = 512 * 1024
        soft_upload_limit_bytes = 256 * 1024
        auto_kickoff_after_upload_enabled = False

    class OversizedVideo:
        filename = "oversized.mp4"
        content_type = "video/mp4"

        def __init__(self) -> None:
            self._sent = False

        async def read(self, _size: int) -> bytes:
            if self._sent:
                return b""
            self._sent = True
            return b"x" * (600 * 1024)

    result = asyncio.run(
        upload_module.run_upload_pipeline(
            video=OversizedVideo(),
            config=TinyLimitConfig(),
            jobs_store={},
            create_job_record=lambda *_args: {},
            kickoff_pipeline=None,
        )
    )

    assert result.normalized_error_code == "upload_too_large"
    assert result.user_facing_error_message == "File too large. Maximum allowed is 512 KB."
