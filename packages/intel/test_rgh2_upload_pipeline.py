from __future__ import annotations

import importlib.util
import shutil
import uuid
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig


def _load_upload_pipeline():
    module_path = Path(__file__).parent / "football_pipeline" / "orchestrator" / "upload_pipeline.py"
    spec = importlib.util.spec_from_file_location("test_upload_pipeline_module", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_upload_pipeline = _load_upload_pipeline().run_upload_pipeline
TEST_TMP_ROOT = Path(__file__).parent / ".tmp_test" / "rgh2_upload"


class DummyUploadFile:
    def __init__(self, filename: str | None, chunks: list[bytes], content_type: str = "video/mp4") -> None:
        self.filename = filename
        self._chunks = list(chunks)
        self.content_type = content_type

    async def read(self, _: int) -> bytes:
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


def make_config(tmp_path: Path, **overrides):
    cfg = PipelineConfig(workspace_dir=tmp_path, **overrides)
    cfg.validate()
    return cfg


def create_job_record(job_id: str, filename: str, saved_file_path: str):
    return {"job_id": job_id, "title": filename, "source_video": saved_file_path, "status": "processing"}


@pytest.fixture
def workspace_tmp_dir() -> Path:
    TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    path = TEST_TMP_ROOT / f"case_{uuid.uuid4().hex[:10]}"
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.mark.asyncio
async def test_upload_file_missing_returns_normalized_error(workspace_tmp_dir: Path):
    result = await run_upload_pipeline(
        video=DummyUploadFile(None, []),
        config=make_config(workspace_tmp_dir),
        jobs_store={},
        create_job_record=create_job_record,
        kickoff_pipeline=None,
    )
    assert result.normalized_error_code == "upload_file_missing"
    assert result.status == "blocked"


@pytest.mark.asyncio
async def test_upload_invalid_type_returns_normalized_error(workspace_tmp_dir: Path):
    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.txt", [b"abc"], content_type="text/plain"),
        config=make_config(workspace_tmp_dir),
        jobs_store={},
        create_job_record=create_job_record,
        kickoff_pipeline=None,
    )
    assert result.normalized_error_code == "upload_invalid_type"


@pytest.mark.asyncio
async def test_upload_too_large_is_blocked(workspace_tmp_dir: Path):
    cfg = make_config(workspace_tmp_dir, max_upload_size_bytes=4)
    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"12345"]),
        config=cfg,
        jobs_store={},
        create_job_record=create_job_record,
        kickoff_pipeline=None,
    )
    assert result.normalized_error_code == "upload_too_large"
    assert result.status == "blocked"


@pytest.mark.asyncio
async def test_upload_success_saves_file_and_job(workspace_tmp_dir: Path):
    jobs = {}
    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc", b"def"]),
        config=make_config(workspace_tmp_dir),
        jobs_store=jobs,
        create_job_record=create_job_record,
        kickoff_pipeline=None,
    )
    assert result.upload_status == "completed"
    assert result.job_id in jobs
    assert Path(result.saved_file_path or "").exists()


@pytest.mark.asyncio
async def test_upload_success_tracks_written_bytes(workspace_tmp_dir: Path):
    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc", b"def"]),
        config=make_config(workspace_tmp_dir),
        jobs_store={},
        create_job_record=create_job_record,
        kickoff_pipeline=None,
    )
    assert result.artifacts["bytes_written"] == 6


@pytest.mark.asyncio
async def test_upload_directory_unavailable_is_normalized(workspace_tmp_dir: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = make_config(workspace_tmp_dir)

    def fail_mkdir(self, *args, **kwargs):
        if str(self).endswith("uploads"):
            raise OSError("disk unavailable")
        return original_mkdir(self, *args, **kwargs)

    original_mkdir = Path.mkdir
    monkeypatch.setattr(Path, "mkdir", fail_mkdir)
    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc"]),
        config=cfg,
        jobs_store={},
        create_job_record=create_job_record,
        kickoff_pipeline=None,
    )
    assert result.normalized_error_code == "upload_directory_unavailable"


@pytest.mark.asyncio
async def test_upload_job_creation_failure_is_isolated(workspace_tmp_dir: Path):
    def broken_create_job_record(*args, **kwargs):
        raise RuntimeError("cannot create job")

    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc"]),
        config=make_config(workspace_tmp_dir),
        jobs_store={},
        create_job_record=broken_create_job_record,
        kickoff_pipeline=None,
    )
    assert result.normalized_error_code == "upload_job_creation_failed"
    assert "could not be created" in (result.user_facing_error_message or "").lower()


@pytest.mark.asyncio
async def test_upload_kickoff_failure_is_isolated(workspace_tmp_dir: Path):
    jobs = {}

    def broken_kickoff(*args, **kwargs):
        raise RuntimeError("kickoff broke")

    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc"]),
        config=make_config(workspace_tmp_dir),
        jobs_store=jobs,
        create_job_record=create_job_record,
        kickoff_pipeline=broken_kickoff,
    )
    assert result.normalized_error_code == "upload_pipeline_kickoff_failed"
    assert result.job_id in jobs


@pytest.mark.asyncio
async def test_upload_can_skip_kickoff_when_disabled(workspace_tmp_dir: Path):
    cfg = make_config(workspace_tmp_dir, auto_kickoff_after_upload_enabled=False)
    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc"]),
        config=cfg,
        jobs_store={},
        create_job_record=create_job_record,
        kickoff_pipeline=lambda *_: (_ for _ in ()).throw(RuntimeError("should not run")),
    )
    assert result.upload_status == "completed"


@pytest.mark.asyncio
async def test_upload_stage_summary_written(workspace_tmp_dir: Path):
    cfg = make_config(workspace_tmp_dir)
    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc"]),
        config=cfg,
        jobs_store={},
        create_job_record=create_job_record,
        kickoff_pipeline=None,
    )
    assert result.summary_path is not None
    assert Path(result.summary_path).exists()


@pytest.mark.asyncio
async def test_upload_duration_is_non_negative(workspace_tmp_dir: Path):
    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc"]),
        config=make_config(workspace_tmp_dir),
        jobs_store={},
        create_job_record=create_job_record,
        kickoff_pipeline=None,
    )
    assert result.upload_duration_ms >= 0


@pytest.mark.asyncio
async def test_upload_error_keeps_technical_details(workspace_tmp_dir: Path):
    def broken_create_job_record(*args, **kwargs):
        raise RuntimeError("broken detail")

    result = await run_upload_pipeline(
        video=DummyUploadFile("clip.mp4", [b"abc"]),
        config=make_config(workspace_tmp_dir),
        jobs_store={},
        create_job_record=broken_create_job_record,
        kickoff_pipeline=None,
    )
    assert result.technical_error_details == "broken detail"
