from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.models import (
    ClipCandidate,
    DirectorPlan,
    ExportArtifact,
    Job,
    RenderJob,
    RenderOutput,
    Scene,
    Tenant,
    Upload,
)
from api.models.base import Base
from api.schemas.render_manifest import RenderManifest
from api.services.intel.render_plan_adapter import RenderExecutionResult
from api.services.render_manifest_builder import ManifestBuildResult
from api.services.r2 import UploadResult
from workers import render_worker


@pytest.fixture()
def render_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


def test_render_worker_persists_each_clip_before_next_and_resumes_missing_clips(
    render_db, monkeypatch, tmp_path: Path
):
    job_id = uuid.uuid4()
    tenant_id = uuid.uuid4()
    upload_id = uuid.uuid4()
    candidate_ids = [uuid.uuid4(), uuid.uuid4()]
    with render_db() as db:
        tenant = Tenant(id=tenant_id, slug="resume-test", name="Resume Test")
        db.add(tenant)
        db.flush()
        db.add(
            Upload(
                id=upload_id,
                tenant_id=tenant_id,
                r2_key="tenant/source.mp4",
                filename="source.mp4",
                sport="football",
                status="ready",
            )
        )
        job = Job(
            id=job_id,
            tenant_id=tenant_id,
            upload_id=upload_id,
            intent="analyze_summary_20",
            status="queued",
        )
        db.add(job)
        db.flush()
        for index, candidate_id in enumerate(candidate_ids):
            scene = Scene(
                id=uuid.uuid4(),
                job_id=job_id,
                tenant_id=tenant_id,
                t_start=float(index * 20),
                t_end=float(index * 20 + 12),
                kind="goal",
            )
            db.add(scene)
            db.flush()
            db.add(
                ClipCandidate(
                    id=candidate_id,
                    job_id=job_id,
                    tenant_id=tenant_id,
                    scene_id=scene.id,
                    t_start=scene.t_start,
                    t_end=scene.t_end,
                )
            )
        db.add(
            DirectorPlan(
                id=uuid.uuid4(),
                job_id=job_id,
                tenant_id=tenant_id,
                model="test",
                prompt_version="v1",
                plan_json={},
            )
        )
        db.commit()

    manifests = tuple(
        RenderManifest(
            render_job_id=str(uuid.uuid4()),
            candidate_id=str(candidate_id),
            upload_id=str(upload_id),
            job_id=str(job_id),
            tenant_id=str(tenant_id),
            source_uri="source.mp4",
            clip_start=float(index * 20),
            clip_end=float(index * 20 + 12),
            duration=12.0,
            platform="youtube_shorts",
            aspect_ratio="9:16",
            output_width=720,
            output_height=1280,
            fps=30,
            bitrate_preset="high",
            bitrate_kbps=2500,
            crf=23,
            renderer="ffmpeg_basic",
            render_style="ffmpeg_basic",
            caption_mode="off",
            crop_mode="center",
            watermark=False,
            watermark_forensic=False,
            normalize_audio=False,
            filename_template="clip_{idx}.mp4",
            output_filename=f"clip_{index + 1}.mp4",
        )
        for index, candidate_id in enumerate(candidate_ids)
    )
    build_result = ManifestBuildResult(manifests=manifests, unrenderable=())
    calls: list[str] = []

    def mock_render(manifest, *, output_dir, timeout_s):
        calls.append(manifest.candidate_id)
        if manifest.candidate_id == str(candidate_ids[1]):
            with render_db() as db:
                assert db.execute(select(func.count(RenderOutput.id))).scalar_one() == 1
                assert db.execute(select(func.count(ExportArtifact.id))).scalar_one() == 1
            if calls.count(str(candidate_ids[1])) == 1:
                return RenderExecutionResult(
                    render_job_id=manifest.render_job_id,
                    candidate_id=manifest.candidate_id,
                    status="failed",
                    renderer=manifest.renderer,
                    error="temporary render failure",
                )

        output = output_dir / manifest.output_filename
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(manifest.candidate_id.encode())
        return RenderExecutionResult(
            render_job_id=manifest.render_job_id,
            candidate_id=manifest.candidate_id,
            status="succeeded",
            output_path=str(output),
            bytes=output.stat().st_size,
            duration_s=manifest.duration,
            renderer=manifest.renderer,
            command=["ffmpeg"],
        )

    monkeypatch.setattr(render_worker, "SessionLocal", render_db)
    monkeypatch.setattr(render_worker, "build_manifests", lambda **_: build_result)
    monkeypatch.setattr(
        render_worker,
        "DirectorPlanContract",
        SimpleNamespace(model_validate=lambda _: SimpleNamespace(version="1")),
    )
    monkeypatch.setattr(render_worker, "render_clip", mock_render)
    monkeypatch.setattr(render_worker, "_embed_c2pa_manifest", lambda *_: None)
    monkeypatch.setattr(render_worker, "_complete_job", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        render_worker,
        "_prepare_source_payload",
        lambda payload, _: payload,
    )
    monkeypatch.setattr(
        "api.config.get_settings",
        lambda: SimpleNamespace(sentry_dsn=None),
    )
    monkeypatch.setattr(
        "api.services.render_output_persistence.emit_usage_event",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr("api.services.billing.record_meter_for_tenant", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        "api.services.r2.put_local_file",
        lambda path, key, **_: UploadResult(
            storage_uri=f"r2://aidirector/{key}",
            key=key,
            bytes=path.stat().st_size,
            verified=True,
        ),
    )

    payload = {"job_id": str(job_id), "source_uri": "source.mp4"}
    with pytest.raises(RuntimeError, match="1 clip render"):
        render_worker._execute_render_job(payload)

    with render_db() as db:
        assert db.execute(select(func.count(RenderOutput.id))).scalar_one() == 1
        assert db.execute(select(func.count(ExportArtifact.id))).scalar_one() == 1
        job = db.get(Job, job_id)
        assert job is not None
        assert job.pipeline_timing["render_persisted_count"] == 1
        assert job.pipeline_timing["render_total_count"] == 2

    result = render_worker._execute_render_job(payload)

    assert calls == [
        str(candidate_ids[0]),
        str(candidate_ids[1]),
        str(candidate_ids[1]),
    ]
    assert result["parallel"] is False
    with render_db() as db:
        assert db.execute(select(func.count(RenderOutput.id))).scalar_one() == 2
        assert db.execute(select(func.count(ExportArtifact.id))).scalar_one() == 2
        assert db.execute(
            select(func.count(RenderJob.id)).where(RenderJob.status == "succeeded")
        ).scalar_one() == 2
        job = db.get(Job, job_id)
        assert job is not None
        assert job.pipeline_timing["render_persisted_count"] == 2
