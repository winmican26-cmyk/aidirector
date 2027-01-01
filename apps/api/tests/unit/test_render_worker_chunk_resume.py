from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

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
from api.schemas.director_plan import SummaryPlan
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
    uploaded_keys: list[str] = []

    def mock_upload(path, key, **_):
        uploaded_keys.append(key)
        return UploadResult(
            storage_uri=f"r2://aidirector/{key}",
            key=key,
            bytes=path.stat().st_size,
            verified=True,
        )

    monkeypatch.setattr("api.services.r2.put_local_file", mock_upload)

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
        failed_chunk = job.pipeline_timing["stages"][
            f"render_chunk:{candidate_ids[1]}:youtube_shorts"
        ]
        assert failed_chunk["status"] == "failed"
        assert failed_chunk["error"] == "temporary render failure"
    assert len(uploaded_keys) == 1

    result = render_worker._execute_render_job(payload)

    assert calls == [
        str(candidate_ids[0]),
        str(candidate_ids[1]),
        str(candidate_ids[1]),
    ]
    assert result["parallel"] is False
    assert len(uploaded_keys) == 2
    with render_db() as db:
        assert db.execute(select(func.count(RenderOutput.id))).scalar_one() == 2
        assert db.execute(select(func.count(ExportArtifact.id))).scalar_one() == 2
        assert db.execute(
            select(func.count(RenderJob.id)).where(RenderJob.status == "succeeded")
        ).scalar_one() == 2
        job = db.get(Job, job_id)
        assert job is not None
        assert job.pipeline_timing["render_persisted_count"] == 2
        resumed_chunk = job.pipeline_timing["stages"][
            f"render_chunk:{candidate_ids[1]}:youtube_shorts"
        ]
        assert resumed_chunk["status"] == "succeeded"
        assert resumed_chunk["error"] is None


def test_summary_video_command_concatenates_persisted_segments_with_audio(tmp_path: Path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    output = tmp_path / "match_highlights.mp4"
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if command[0] == "ffmpeg":
            Path(command[-1]).write_bytes(b"summary mp4")
            return SimpleNamespace(stdout="", stderr="")
        if "-select_streams" in command:
            return SimpleNamespace(stdout="0\n", stderr="")
        return SimpleNamespace(stdout="120.0\n", stderr="")

    segments = [
        SimpleNamespace(start_s=10, end_s=40),
        SimpleNamespace(start_s=60, end_s=150),
    ]
    with patch("workers.render_worker.subprocess.run", side_effect=run):
        duration = render_worker._render_summary_video(
            source_uri=str(source),
            segments=segments,
            output_path=output,
        )

    assert duration == 120.0
    assert output.read_bytes() == b"summary mp4"
    ffmpeg_command = next(command for command in calls if command[0] == "ffmpeg")
    graph = ffmpeg_command[ffmpeg_command.index("-filter_complex") + 1]
    assert "concat=n=2:v=1:a=1" in graph
    assert "trim=start=10.000:end=40.000" in graph
    assert "trim=start=60.000:end=150.000" in graph
    assert "[outa]" in ffmpeg_command


def test_summary_render_persists_one_export_and_skips_it_on_retry(
    render_db, monkeypatch, tmp_path: Path
):
    from api.services.r2 import UploadResult

    job_id = uuid.uuid4()
    tenant_id = uuid.uuid4()
    upload_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    with render_db() as db:
        db.add(Tenant(id=tenant_id, slug="summary-test", name="Summary Test"))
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
            intent="analyze_summary_4",
            status="running",
        )
        db.add(job)
        db.flush()
        scene = Scene(
            id=uuid.uuid4(),
            job_id=job_id,
            tenant_id=tenant_id,
            t_start=10,
            t_end=20,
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
                t_start=10,
                t_end=20,
            )
        )
        db.commit()

    summary_plan = SummaryPlan.model_validate(
        {
            "target_duration_s": 240,
            "planned_duration_s": 240,
            "source_duration_s": 300,
            "segments": [
                {
                    "candidate_id": str(candidate_id),
                    "order": 0,
                    "event_type": "goal",
                    "start_s": 10,
                    "end_s": 20,
                    "reason": "Detected goal event",
                    "required": True,
                },
                {
                    "candidate_id": "context-0",
                    "order": 1,
                    "event_type": "context",
                    "start_s": 30,
                    "end_s": 260,
                    "reason": "Match context",
                    "required": False,
                },
            ],
        }
    )
    plan = SimpleNamespace(version="2", summary_plan=summary_plan)
    render_calls = []

    def mock_summary(*, source_uri, segments, output_path):
        render_calls.append((source_uri, segments))
        output_path.write_bytes(b"rendered match highlights")
        return 240.0

    monkeypatch.setattr(render_worker, "SessionLocal", render_db)
    monkeypatch.setattr(render_worker, "_render_summary_video", mock_summary)
    monkeypatch.setattr(
        "api.services.r2.put_local_file",
        lambda path, key, **_: UploadResult(
            storage_uri=f"r2://aidirector/{key}",
            key=key,
            bytes=path.stat().st_size,
            verified=True,
        ),
    )
    monkeypatch.setattr(
        "api.services.render_output_persistence.emit_usage_event",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "api.services.billing.record_meter_for_tenant",
        lambda *_args, **_kwargs: None,
    )

    first = render_worker._render_and_persist_summary(
        job_id=job_id,
        plan=plan,
        source_uri="source.mp4",
        output_dir=tmp_path,
    )
    replay = render_worker._render_and_persist_summary(
        job_id=job_id,
        plan=plan,
        source_uri="source.mp4",
        output_dir=tmp_path,
    )

    assert first is not None and first["status"] == "succeeded"
    assert replay is not None and replay["status"] == "replayed"
    assert len(render_calls) == 1
    with render_db() as db:
        assert db.execute(select(func.count(RenderJob.id))).scalar_one() == 1
        assert db.execute(select(func.count(RenderOutput.id))).scalar_one() == 1
        assert db.execute(select(func.count(ExportArtifact.id))).scalar_one() == 1
        output = db.execute(select(RenderOutput)).scalar_one()
        export = db.execute(select(ExportArtifact)).scalar_one()
        assert output.output_metadata["kind"] == "long_form"
        assert output.duration_s == 240
        assert export.filename == "match_highlights.mp4"
        assert export.platform == "long_form"
        assert export.artifact_metadata["target_duration_s"] == 240


def test_upload_analysis_plan_render_exports_and_job_view_end_to_end(
    render_db, monkeypatch, tmp_path: Path
):
    from api.models import JobStatus
    from api.routers.uploads import mark_complete
    from api.services.job_view_service import build_job_view
    from workers import scene_analysis_worker

    job_id = uuid.uuid4()
    tenant_id = uuid.uuid4()
    upload_id = uuid.uuid4()
    source_path = tmp_path / "source.mp4"
    source_path.write_bytes(b"source-video")
    settings = SimpleNamespace(
        sentry_dsn=None,
        env="test",
        r2_account_id="account",
        r2_access_key_id="access",
        r2_secret_access_key="secret",
        r2_bucket="bucket",
    )
    with render_db() as db:
        tenant = Tenant(id=tenant_id, slug="e2e-test", name="E2E Test")
        db.add(tenant)
        db.flush()
        upload = Upload(
            id=upload_id,
            tenant_id=tenant_id,
            r2_key="tenant/source.mp4",
            filename="source.mp4",
            bytes=1024,
            duration_s=300,
            sport="football",
            status="pending",
            upload_metadata={"content_type": "video/mp4"},
        )
        db.add(upload)
        db.add(
            Job(
                id=job_id,
                tenant_id=tenant_id,
                upload_id=upload_id,
                intent="analyze_summary_4",
                status="queued",
            )
        )
        db.commit()
        monkeypatch.setattr(
            "api.services.r2.head_object",
            lambda _key: {"ContentLength": 1024, "ContentType": "video/mp4"},
        )
        mark_complete(upload_id, tenant, db)

    class FakeStorage:
        @staticmethod
        def download_file(_bucket, _key, destination):
            Path(destination).write_bytes(b"source-video")

    class FakeQueue:
        def __init__(self):
            self.enqueue_calls = []

        @staticmethod
        def fetch_job(_job_id):
            return None

        def enqueue(self, *args, **kwargs):
            self.enqueue_calls.append((args, kwargs))

    queue = FakeQueue()
    monkeypatch.setattr(scene_analysis_worker, "SessionLocal", render_db)
    monkeypatch.setattr(render_worker, "SessionLocal", render_db)
    monkeypatch.setattr(scene_analysis_worker, "get_settings", lambda: settings)
    monkeypatch.setattr("api.config.get_settings", lambda: settings)
    monkeypatch.setattr("api.services.r2.is_r2_configured", lambda: True)
    monkeypatch.setattr("boto3.client", lambda *_args, **_kwargs: FakeStorage())
    monkeypatch.setattr("api.services.llm_orchestrator.orchestrator_model_name", lambda *_: "test")
    monkeypatch.setattr(scene_analysis_worker, "queue_for", lambda name: queue)
    monkeypatch.setattr(
        scene_analysis_worker,
        "_run_omega_clips",
        lambda *_args, **_kwargs: (
            [
                {
                    "event_id": "goal-1",
                    "start_s": 10.0,
                    "end_s": 20.0,
                    "label": "goal",
                    "fi_score": 9.0,
                    "truth_source": "primary",
                    "event_source": "scoreboard_detector",
                }
            ],
            300.0,
            None,
        ),
    )
    monkeypatch.setattr(
        scene_analysis_worker,
        "_run_director_agent",
        lambda _job_id, candidates, _log, **_kwargs: {
            "selected_clips": [{"candidate_id": candidates[0]["candidate_id"]}],
            "selection_source": "director_llm",
        },
    )
    analysis_result = scene_analysis_worker.run_analysis({"job_id": str(job_id)})
    assert analysis_result["status"] == "rendering"
    assert queue.enqueue_calls[0][0][0] == "workers.render_worker.execute_render_job"

    clip_render_calls = []

    def fake_clip_render(manifest, *, output_dir, timeout_s):
        clip_render_calls.append(manifest.candidate_id)
        output = output_dir / manifest.output_filename
        output.write_bytes(b"rendered short clip")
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

    summary_render_calls = []

    def fake_summary_render(*, source_uri, segments, output_path):
        summary_render_calls.append(len(segments))
        output_path.write_bytes(b"rendered summary")
        return 240.0

    transcription_calls = []

    monkeypatch.setattr(render_worker, "render_clip", fake_clip_render)
    monkeypatch.setattr(render_worker, "_render_summary_video", fake_summary_render)
    monkeypatch.setattr(render_worker, "_embed_c2pa_manifest", lambda *_args: None)
    monkeypatch.setattr(render_worker, "_embed_forensic_watermark", lambda *_args: None)
    monkeypatch.setattr(
        "api.services.transcribe.transcribe_to_srt",
        lambda _source, _start, _end, path: (
            transcription_calls.append(path)
            or SimpleNamespace(engine="fallback", segments=1, srt_path=path)
        ),
    )
    monkeypatch.setattr(
        "api.services.r2.put_local_file",
        lambda path, key, **_: UploadResult(
            storage_uri=f"r2://aidirector/{key}",
            key=key,
            bytes=path.stat().st_size,
            verified=True,
        ),
    )
    monkeypatch.setattr(
        "api.services.r2.storage_url",
        lambda _uri, *, response_content_disposition=None, **_kwargs: (
            f"https://media.example/{response_content_disposition or 'inline'}.mp4"
        ),
    )
    monkeypatch.setattr("api.services.billing.record_meter_for_tenant", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        "api.services.render_output_persistence.emit_usage_event",
        lambda *_args, **_kwargs: None,
    )

    render_result = render_worker._execute_render_job(
        {
            "job_id": str(job_id),
            "source_uri": str(source_path),
            "source_path": str(source_path),
        }
    )
    assert len(transcription_calls) == 1

    with render_db() as db:
        tenant = db.get(Tenant, tenant_id)
        upload = db.get(Upload, upload_id)
        job = db.get(Job, job_id)
        plan = db.execute(select(DirectorPlan).where(DirectorPlan.job_id == job_id)).scalar_one()
        assert tenant is not None and upload is not None and job is not None
        assert upload.status == "ready"
        assert job.status == JobStatus.SUCCEEDED.value
        assert plan.plan_json["summary_plan"]["target_duration_s"] == 240
        assert len(plan.plan_json["summary_plan"]["segments"]) > 1
        assert db.execute(select(func.count(ExportArtifact.id))).scalar_one() == 4
        assert render_result["total_renders"] == 3
        view = build_job_view(db, tenant=tenant, job_id=job_id)
        assert view is not None
        assert len(view.exports) == 4
        assert any(
            artifact.filename == "match_highlights.mp4"
            and artifact.download_url
            and artifact.preview_url
            for artifact in view.exports
        )
        assert job.pipeline_timing["stages"]["analysis"]["status"] == "succeeded"
        assert job.pipeline_timing["stages"]["plan"]["status"] == "succeeded"
        assert job.pipeline_timing["stages"]["render"]["status"] == "succeeded"
        assert job.pipeline_timing["stages"]["long_form_upload"]["status"] == "succeeded"
        job.status = JobStatus.RETRYING.value
        db.commit()

    replay = render_worker._execute_render_job(
        {
            "job_id": str(job_id),
            "source_uri": str(source_path),
            "source_path": str(source_path),
        }
    )
    assert replay["renders"]
    assert len(clip_render_calls) == 3
    assert len(summary_render_calls) == 1
    assert len(transcription_calls) == 1
    with render_db() as db:
        assert db.execute(select(func.count(RenderJob.id))).scalar_one() == 4
        assert db.execute(select(func.count(RenderOutput.id))).scalar_one() == 4
        assert db.execute(select(func.count(ExportArtifact.id))).scalar_one() == 4
