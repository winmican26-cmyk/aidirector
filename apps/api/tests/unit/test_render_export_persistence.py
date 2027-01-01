from __future__ import annotations
from types import SimpleNamespace

import uuid
import logging
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi import Response
from pydantic import ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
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
from api.schemas.director_plan import DIRECTOR_PLAN_VERSION, SummaryPlan
from api.schemas.render_manifest import RenderManifest
from api.services.intel.render_plan_adapter import RenderExecutionResult
from api.services.r2 import UploadResult
from api.services.render_output_persistence import persist_render_export
from workers.scene_analysis_worker import (
    _analysis_only_pipeline_config,
    _build_summary_plan,
    _event_detection_provenance,
    _detected_event_coverage,
    _persist_analysis_result,
    _reuse_existing_candidate_ids,
    _require_publishable_detection,
    _select_candidates_with_goal_guarantee,
    _summary_target_range,
)
from workers.render_worker import _prepare_source_payload


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _make_render_rows(db: Session, *, platform: str) -> tuple[Job, RenderJob, ClipCandidate]:
    tenant = Tenant(id=uuid.uuid4(), slug="render-test", name="Render Test")
    db.add(tenant)
    db.flush()
    upload = Upload(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        r2_key="tenant/source.mp4",
        filename="source.mp4",
        sport="football",
        status="ready",
    )
    db.add(upload)
    db.flush()
    job = Job(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        upload_id=upload.id,
        intent="analyze_summary_20",
        status="running",
    )
    db.add(job)
    db.flush()
    scene = Scene(
        id=uuid.uuid4(),
        job_id=job.id,
        tenant_id=tenant.id,
        t_start=12.0,
        t_end=28.0,
        kind="goal",
    )
    db.add(scene)
    db.flush()
    candidate = ClipCandidate(
        id=uuid.uuid4(),
        job_id=job.id,
        tenant_id=tenant.id,
        scene_id=scene.id,
        t_start=12.0,
        t_end=28.0,
    )
    db.add(candidate)
    db.flush()
    render_job = RenderJob(
        id=uuid.uuid4(),
        job_id=job.id,
        tenant_id=tenant.id,
        candidate_id=candidate.id,
        pipeline="long_form" if platform == "long_form" else "ffmpeg_basic",
        platform=platform,
        status="rendering",
        settings={},
    )
    db.add(render_job)
    db.commit()
    return job, render_job, candidate


def _mock_upload(path: Path, key: str, *, content_type: str | None = None) -> UploadResult:
    assert path.suffix == ".mp4"
    assert content_type == "video/mp4"
    return UploadResult(
        storage_uri=f"r2://aidirector/{key}",
        key=key,
        bytes=path.stat().st_size,
        verified=True,
    )


def test_signed_video_urls_override_mime_and_disposition():
    from api.services import r2

    client = SimpleNamespace(
        generate_presigned_url=lambda operation, *, Params, ExpiresIn: (
            operation,
            Params,
            ExpiresIn,
        )
    )
    with (
        patch("api.services.r2.is_r2_configured", return_value=True),
        patch("api.services.r2.get_settings", return_value=SimpleNamespace(r2_bucket="bucket")),
        patch("api.services.r2._client", return_value=client),
    ):
        operation, params, expires = r2.signed_get_url(
            "tenant/clip.mp4",
            expires_s=900,
            response_content_disposition="inline", response_content_type="video/mp4",
        )

    assert operation == "get_object"
    assert params == {
        "Bucket": "bucket",
        "Key": "tenant/clip.mp4",
        "ResponseContentDisposition": "inline",
        "ResponseContentType": "video/mp4",
    }
    assert expires == 900


def test_legacy_preview_is_remuxed_to_cached_h264_faststart(
    db_session: Session,
):
    from api.routers.exports import get_export_preview_url

    job, render_job, _candidate = _make_render_rows(db_session, platform="youtube_shorts")
    output = RenderOutput(
        id=uuid.uuid4(),
        render_job_id=render_job.id,
        tenant_id=job.tenant_id,
        r2_key="r2://bucket/legacy/clip.mp4",
        aspect_ratio="9:16",
        duration_s=16.0,
        bytes=100,
        output_metadata={},
    )
    db_session.add(output)
    db_session.commit()

    settings = type(
        "Settings",
        (),
        {
            "r2_account_id": "account",
            "r2_access_key_id": "access",
            "r2_secret_access_key": "secret",
            "r2_bucket": "bucket",
        },
    )()
    fake_client = type(
        "FakeS3Client",
        (),
        {
            "download_file": lambda self, bucket, key, destination: Path(destination).write_bytes(
                b"legacy video"
            )
        },
    )()
    commands: list[list[str]] = []
    tenant = db_session.get(Tenant, job.tenant_id)
    assert tenant is not None

    def fake_ffmpeg(args, **kwargs):
        commands.append(args)
        Path(args[-1]).write_bytes(b"browser compatible preview")

    with (
        patch("api.services.r2.head_object", return_value=None),
        patch("api.services.r2.put_local_file") as put_preview,
        patch("api.services.r2.is_r2_configured", return_value=True),
        patch(
            "api.services.r2.signed_get_url",
            return_value="https://media.example/preview.mp4",
        ) as sign,
        patch("api.config.get_settings", return_value=settings),
        patch("boto3.client", return_value=fake_client),
        patch("api.routers.exports.subprocess.run", side_effect=fake_ffmpeg),
    ):
        result = get_export_preview_url(output.id, tenant, db_session, SimpleNamespace(base_url="https://api.example/"))

    assert result.preview_url.startswith(f"https://api.example/api/exports/{output.id}/preview?expires_at=")
    assert put_preview.call_args.args[1] == f"previews/{output.id}/h264-faststart-v2.mp4"
    assert put_preview.call_args.kwargs["content_type"] == "video/mp4"
    assert commands[0][commands[0].index("-c:v") + 1] == "libx264"
    assert commands[0][commands[0].index("-pix_fmt") + 1] == "yuv420p"
    assert commands[0][commands[0].index("-movflags") + 1] == "+faststart"
    assert commands[0][commands[0].index("-threads") + 1] == "2"
def test_clip_render_persists_one_output_and_export_on_retry(db_session: Session, tmp_path: Path):
    job, render_job, candidate = _make_render_rows(db_session, platform="youtube_shorts")
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"rendered clip bytes")
    manifest = RenderManifest.model_construct(
        render_job_id=str(render_job.id),
        candidate_id=str(candidate.id),
        platform="youtube_shorts",
        aspect_ratio="9:16",
        renderer="ffmpeg_basic",
        render_style="ffmpeg_basic",
        output_container="mp4",
    )
    result = RenderExecutionResult(
        render_job_id=str(render_job.id),
        candidate_id=str(candidate.id),
        status="succeeded",
        output_path=str(mp4),
        bytes=mp4.stat().st_size,
        duration_s=16.0,
        renderer="ffmpeg_basic",
        command=["ffmpeg"],
        elapsed_seconds=1.0,
    )
    with (
        patch("api.services.r2.put_local_file", side_effect=_mock_upload) as upload_file,
        patch("api.services.billing.record_meter_for_tenant"),
    ):
        output, export = persist_render_export(
            db_session,
            job=job,
            render_job=render_job,
            candidate_id=candidate.id,
            platform="youtube_shorts",
            aspect_ratio="9:16",
            duration_s=16.0,
            content_bytes=mp4.stat().st_size,
            local_path=mp4,
            manifest=manifest,
            result=result,
        )
        db_session.commit()
        retried_output, retried_export = persist_render_export(
            db_session,
            job=job,
            render_job=render_job,
            candidate_id=candidate.id,
            platform="youtube_shorts",
            aspect_ratio="9:16",
            duration_s=16.0,
            content_bytes=mp4.stat().st_size,
            local_path=mp4,
            manifest=manifest,
            result=result,
        )

    assert output.r2_key == f"r2://aidirector/{export.storage_uri.split('/', 3)[-1]}"
    assert output.bytes == mp4.stat().st_size
    assert output.duration_s == 16.0
    assert export.export_status == "uploaded"
    assert export.content_bytes == mp4.stat().st_size
    assert retried_output.id == output.id
    assert retried_export.id == export.id
    assert upload_file.call_count == 1
    assert db_session.execute(select(func.count(RenderOutput.id))).scalar_one() == 1
    assert db_session.execute(select(func.count(ExportArtifact.id))).scalar_one() == 1


def test_missing_export_can_be_regenerated_without_duplicate_output(
    db_session: Session,
    tmp_path: Path,
):
    job, render_job, candidate = _make_render_rows(db_session, platform="youtube_shorts")
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"rendered clip bytes")
    manifest = RenderManifest.model_construct(
        render_job_id=str(render_job.id),
        candidate_id=str(candidate.id),
        platform="youtube_shorts",
        aspect_ratio="9:16",
        renderer="ffmpeg_basic",
        render_style="ffmpeg_basic",
        output_container="mp4",
    )
    result = RenderExecutionResult(
        render_job_id=str(render_job.id),
        candidate_id=str(candidate.id),
        status="succeeded",
        output_path=str(mp4),
        bytes=mp4.stat().st_size,
        duration_s=16.0,
        renderer="ffmpeg_basic",
        command=["ffmpeg"],
        elapsed_seconds=1.0,
    )
    with (
        patch("api.services.r2.put_local_file", side_effect=_mock_upload),
        patch("api.services.billing.record_meter_for_tenant"),
    ):
        output, export = persist_render_export(
            db_session,
            job=job,
            render_job=render_job,
            candidate_id=candidate.id,
            platform="youtube_shorts",
            aspect_ratio="9:16",
            duration_s=16.0,
            content_bytes=mp4.stat().st_size,
            local_path=mp4,
            manifest=manifest,
            result=result,
        )
        db_session.commit()
        db_session.delete(export)
        db_session.commit()
        recovered_output, recovered_export = persist_render_export(
            db_session,
            job=job,
            render_job=render_job,
            candidate_id=candidate.id,
            platform="youtube_shorts",
            aspect_ratio="9:16",
            duration_s=16.0,
            content_bytes=mp4.stat().st_size,
            local_path=mp4,
            manifest=manifest,
            result=result,
        )
        db_session.commit()

    assert recovered_output.id == output.id
    assert recovered_export.id == export.id
    assert db_session.execute(select(func.count(RenderOutput.id))).scalar_one() == 1
    assert db_session.execute(select(func.count(ExportArtifact.id))).scalar_one() == 1


def test_unverified_r2_upload_does_not_mark_render_complete(
    db_session: Session,
    tmp_path: Path,
):
    job, render_job, candidate = _make_render_rows(db_session, platform="youtube_shorts")
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"rendered clip bytes")
    unverified_upload = UploadResult(
        storage_uri="r2://aidirector/unverified.mp4",
        key="unverified.mp4",
        bytes=mp4.stat().st_size,
        verified=False,
    )

    with patch("api.services.r2.put_local_file", return_value=unverified_upload):
        with pytest.raises(RuntimeError, match="did not verify"):
            persist_render_export(
                db_session,
                job=job,
                render_job=render_job,
                candidate_id=candidate.id,
                platform="youtube_shorts",
                aspect_ratio="9:16",
                duration_s=16.0,
                content_bytes=mp4.stat().st_size,
                local_path=mp4,
            )

    assert render_job.status == "rendering"
    assert db_session.execute(select(func.count(RenderOutput.id))).scalar_one() == 0
    assert db_session.execute(select(func.count(ExportArtifact.id))).scalar_one() == 0


def test_long_form_summary_persists_and_is_exposed_with_download_urls(
    db_session: Session, tmp_path: Path
):
    from api.routers.exports import get_export_url
    from api.routers.renders import _serialize
    from api.services.job_view_service import build_job_view

    job, render_job, candidate = _make_render_rows(db_session, platform="long_form")
    mp4 = tmp_path / "match_highlights.mp4"
    mp4.write_bytes(b"rendered match summary")
    with (
        patch("api.services.r2.put_local_file", side_effect=_mock_upload),
        patch("api.services.billing.record_meter_for_tenant"),
    ):
        output, export = persist_render_export(
            db_session,
            job=job,
            render_job=render_job,
            candidate_id=candidate.id,
            platform="long_form",
            aspect_ratio="16:9",
            duration_s=1200.0,
            content_bytes=mp4.stat().st_size,
            local_path=mp4,
            kind="long_form",
            filename="match_highlights.mp4",
            output_metadata={"format": "mp4", "summary_minutes": 20},
            artifact_metadata={"summary_minutes": 20},
        )
        db_session.commit()
    job.pipeline_timing = {
        "stages": {
            "long_form_render": {
                "status": "succeeded",
                "error": None,
                "started_at": "2026-01-01T00:00:00+00:00",
                "finished_at": "2026-01-01T00:01:00+00:00",
                "updated_at": "2026-01-01T00:01:00+00:00",
            }
        }
    }
    db_session.commit()

    tenant = db_session.get(Tenant, job.tenant_id)
    assert tenant is not None
    with patch(
        "api.services.r2.storage_url",
        side_effect=lambda uri, *, response_content_disposition=None, **kwargs: (
            f"https://media.example/{response_content_disposition}.mp4"
        ),
    ):
        view = build_job_view(db_session, tenant=tenant, job_id=job.id)
        render = _serialize(db_session, render_job)

    assert export.filename == "match_highlights.mp4"
    assert export.platform == "long_form"
    assert export.artifact_metadata["kind"] == "long_form"
    assert export.artifact_metadata["summary_minutes"] == 20
    assert render.output is not None
    assert render.output.preview_url == "https://media.example/inline.mp4"
    assert render.output.download_url == "https://media.example/attachment.mp4"
    assert view is not None
    assert view.render_outputs[0].preview_url == "https://media.example/None.mp4"
    assert view.render_outputs[0].download_url == "https://media.example/attachment.mp4"
    assert view.exports[0].preview_url == "https://media.example/None.mp4"
    assert view.exports[0].download_url == "https://media.example/attachment.mp4"
    assert view.job.pipeline_timing["stages"]["long_form_render"]["status"] == "succeeded"

    with (
        patch("api.services.r2.head_object", return_value={"ContentLength": mp4.stat().st_size}),
        patch(
            "api.services.r2.signed_get_url",
            side_effect=[
                "https://media.example/None/None.mp4",
                "https://media.example/attachment.mp4",
            ],
        ) as signed_get_url,
        patch("api.services.provenance.ProvSigner.from_env", side_effect=RuntimeError("disabled")),
    ):
        url_response = get_export_url(output.id, tenant, db_session, Response())
    assert url_response.preview_url == "https://media.example/None/None.mp4"
    assert url_response.download_url == url_response.url == "https://media.example/attachment.mp4"
    assert signed_get_url.call_args_list[0].kwargs == {"expires_s": 3600}
    assert signed_get_url.call_args_list[1].kwargs == {
        "expires_s": 3600,
        "response_content_disposition": "attachment",
        "response_content_type": "video/mp4",
    }


@pytest.mark.parametrize(
    ("intent", "expected"),
    [
        ("analyze_summary_4", (240.0, 360.0)),
        ("analyze_summary_10", (600.0, 720.0)),
        ("analyze_summary_20", (1200.0, 1320.0)),
        ("analyze_summary_30", (1800.0, 1920.0)),
        ("analyze", (1200.0, 1320.0)),
    ],
)
def test_summary_intent_sets_long_form_target(intent: str, expected: tuple[float, float]):
    assert _summary_target_range(intent) == expected


def test_analysis_worker_config_disables_all_render_stages(tmp_path: Path):
    observed = {}

    def config_factory(**kwargs):
        observed.update(kwargs)
        return kwargs

    _analysis_only_pipeline_config(
        config_factory,
        source_path=tmp_path / "source.mp4",
        workspace=tmp_path,
        intent="analyze_summary_4",
    )

    assert observed["final_render_export_enabled"] is False
    assert observed["long_form_enabled"] is False
    assert observed["render_execution_enabled"] is False
    assert observed["long_form_target_duration_min_sec"] == 240
    assert observed["long_form_target_duration_max_sec"] == 360


def test_persisted_summary_plan_is_versioned_ordered_and_source_bounded():
    candidates = [
        {
            "candidate_id": "goal-1",
            "start_s": 50,
            "end_s": 75,
            "label": "goal",
        },
        {
            "candidate_id": "tackle-1",
            "start_s": 10,
            "end_s": 20,
            "label": "tackle",
        },
    ]

    plan = _build_summary_plan(
        candidates,
        intent="analyze_summary_4",
        source_duration_s=180,
    )

    assert plan["version"] == "1"
    assert plan["target_duration_s"] == 180
    validated = SummaryPlan.model_validate(plan)
    assert validated.output_limit == 2
    assert DIRECTOR_PLAN_VERSION == "2"
    assert [
        segment["candidate_id"]
        for segment in plan["segments"]
        if segment["event_type"] != "context"
    ] == [
        "tackle-1",
        "goal-1",
    ]
    assert plan["planned_duration_s"] == pytest.approx(180)
    assert next(
        segment for segment in plan["segments"] if segment["candidate_id"] == "goal-1"
    )["required"] is True
    assert all(segment["end_s"] <= plan["source_duration_s"] for segment in plan["segments"])


@pytest.mark.parametrize(
    ("intent", "expected_duration"),
    [
        ("analyze_summary_4", 240.0),
        ("analyze_summary_10", 600.0),
        ("analyze_summary_20", 1200.0),
        ("analyze_summary_30", 1800.0),
    ],
)
def test_summary_plan_drives_actual_duration_with_source_cap(intent: str, expected_duration: float):
    plan = _build_summary_plan(
        [
            {
                "candidate_id": "goal-1",
                "start_s": 300,
                "end_s": 330,
                "label": "goal",
            }
        ],
        intent=intent,
        source_duration_s=2400,
    )

    assert plan["target_duration_s"] == expected_duration
    assert plan["planned_duration_s"] == pytest.approx(expected_duration)
    assert sum(
        segment["end_s"] - segment["start_s"] for segment in plan["segments"]
    ) == pytest.approx(expected_duration)


def test_render_worker_downloads_r2_source_before_ffmpeg(tmp_path: Path):
    settings = type(
        "Settings",
        (),
        {
            "r2_account_id": "account",
            "r2_access_key_id": "access",
            "r2_secret_access_key": "secret",
            "r2_bucket": "bucket",
        },
    )()
    client = type(
        "FakeS3Client",
        (),
        {
            "download_file": lambda self, bucket, key, destination: (
                Path(destination).write_bytes(b"source video")
            )
        },
    )()

    with (
        patch("api.config.get_settings", return_value=settings),
        patch("boto3.client", return_value=client) as boto_client,
    ):
        prepared = _prepare_source_payload(
            {"job_id": str(uuid.uuid4()), "source_uri": "tenant/upload/source.mp4"},
            tmp_path,
        )

    boto_client.assert_called_once()
    assert prepared["source_path"] == prepared["source_uri"]
    assert Path(prepared["source_path"]).read_bytes() == b"source video"


def test_scene_analysis_retry_upserts_stable_candidates(db_session: Session):
    tenant = Tenant(id=uuid.uuid4(), slug="analysis-test", name="Analysis Test")
    db_session.add(tenant)
    db_session.flush()
    upload = Upload(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        r2_key="tenant/source.mp4",
        filename="source.mp4",
        sport="football",
        status="ready",
    )
    db_session.add(upload)
    db_session.flush()
    job = Job(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        upload_id=upload.id,
        intent="analyze_summary_20",
        status="running",
    )
    db_session.add(job)
    db_session.flush()
    candidate_id = str(uuid.uuid5(job.id, "stable-candidate"))
    candidates = [
        {
            "candidate_id": candidate_id,
            "start_s": 12.0,
            "end_s": 28.0,
            "label": "goal",
            "truth_source": "fallback",
            "truth_fallback_reason": "primary detector unavailable",
            "event_source": "heuristic_fallback",
            "selection_source": "deterministic_fallback",
        }
    ]

    _persist_analysis_result(db_session, job=job, candidates=candidates, log=logging.getLogger())
    db_session.flush()
    _persist_analysis_result(db_session, job=job, candidates=candidates, log=logging.getLogger())
    db_session.flush()

    stored_candidate = db_session.get(ClipCandidate, uuid.UUID(candidate_id))
    assert stored_candidate is not None
    assert stored_candidate.scores["detection_source"] == "fallback"
    assert stored_candidate.scores["selection_source"] == "deterministic_fallback"
    assert db_session.execute(
        select(func.count(ClipCandidate.id)).where(ClipCandidate.job_id == job.id)
    ).scalar_one() == 1
    assert db_session.execute(
        select(func.count(Scene.id)).where(Scene.job_id == job.id)
    ).scalar_one() == 1


def test_retry_reuses_legacy_candidate_id_for_same_detected_window(db_session: Session):
    job, _, candidate = _make_render_rows(db_session, platform="youtube_shorts")
    retried_candidates = [
        {
            "candidate_id": str(uuid.uuid5(job.id, "new-format-candidate")),
            "start_s": candidate.t_start,
            "end_s": candidate.t_end,
            "label": "goal",
        }
    ]

    _reuse_existing_candidate_ids(db_session, str(job.id), retried_candidates)

    assert retried_candidates[0]["candidate_id"] == str(candidate.id)


def test_short_form_selection_keeps_every_goal_even_above_clip_cap():
    candidates = [
        {
            "candidate_id": f"goal-{index}",
            "start_s": index * 30,
            "end_s": index * 30 + 15,
            "label": "goal",
            "fi_score": 8,
        }
        for index in range(7)
    ] + [
        {
            "candidate_id": "best-save",
            "start_s": 240,
            "end_s": 255,
            "label": "save",
            "fi_score": 10,
        },
        {
            "candidate_id": "weak-dribble",
            "start_s": 270,
            "end_s": 285,
            "label": "dribble",
            "fi_score": 2,
        },
    ]

    selected = _select_candidates_with_goal_guarantee(candidates, [], maximum=6)

    assert {candidate["candidate_id"] for candidate in selected} == {
        f"goal-{index}" for index in range(7)
    }


def test_short_form_selects_best_available_action_events_within_cap():
    candidates = [
        {"candidate_id": "low-dribble", "start_s": 0, "end_s": 10, "label": "dribble", "fi_score": 4},
        {"candidate_id": "best-dribble", "start_s": 10, "end_s": 20, "label": "dribble", "fi_score": 9},
        {"candidate_id": "best-tackle", "start_s": 20, "end_s": 30, "label": "tackle", "fi_score": 8},
        {"candidate_id": "best-save", "start_s": 30, "end_s": 40, "label": "save", "fi_score": 10},
    ]

    selected = _select_candidates_with_goal_guarantee(candidates, [], maximum=3)

    assert {candidate["candidate_id"] for candidate in selected} == {
        "best-dribble",
        "best-tackle",
        "best-save",
    }


def test_coverage_reports_dropped_action_and_includes_all_goals_long_form():
    candidates = [
        {
            "candidate_id": "goal-1",
            "start_s": 10,
            "end_s": 20,
            "label": "goal",
            "fi_score": 8,
        },
        {
            "candidate_id": "save-1",
            "start_s": 30,
            "end_s": 40,
            "label": "save",
            "fi_score": 7,
        },
        {
            "candidate_id": "goal-2",
            "start_s": 50,
            "end_s": 60,
            "label": "goal",
            "fi_score": 9,
        },
    ]
    selected = _select_candidates_with_goal_guarantee(candidates, [], maximum=1)
    summary_plan = _build_summary_plan(
        candidates,
        intent="analyze_summary_4",
        source_duration_s=240,
    )

    coverage = _detected_event_coverage(
        candidates,
        selected,
        summary_plan,
        short_clip_limit=1,
    )

    assert {event["candidate_id"] for event in coverage["short_form"]["included_events"]} == {
        "goal-1",
        "goal-2",
    }
    assert coverage["short_form"]["dropped_events"] == [
        {
            "candidate_id": "save-1",
            "event_type": "save",
            "start_s": 30.0,
            "end_s": 40.0,
            "reason": (
                "not included because the short-form cap was reserved for goals "
                "or higher-ranked detected moments"
            ),
        }
    ]
    assert {event["candidate_id"] for event in coverage["long_form"]["included_events"]} == {
        "goal-1",
        "goal-2",
        "save-1",
    }


def test_fallback_detection_provenance_is_read_from_event_generation_stage():
    result = {"truth_stage_summary": {"event_generation": "real"}}
    report = {
        "truth_stage_details": {
            "event_generation": {
                "truth_source": "fallback",
                "truth_fallback_reason": "primary detector unavailable",
            }
        }
    }

    assert _event_detection_provenance(result, report) == (
        "fallback",
        "primary detector unavailable",
    )
    _require_publishable_detection("fallback", "primary detector unavailable")
    with pytest.raises(RuntimeError, match="synthetic"):
        _require_publishable_detection("synthetic", "no real goal evidence")


@pytest.mark.parametrize("initial_status", ["failed", "succeeded"])
def test_retry_requeues_exportless_job_in_place(
    db_session: Session,
    initial_status: str,
):
    from api.routers.jobs import retry_job

    job, _, candidate = _make_render_rows(db_session, platform="long_form")
    tenant = db_session.get(Tenant, job.tenant_id)
    assert tenant is not None
    job.status = initial_status
    db_session.add(
        DirectorPlan(
            id=uuid.uuid4(),
            job_id=job.id,
            tenant_id=job.tenant_id,
            model="test",
            prompt_version="v1",
            plan_json={
                "selected_candidates": [
                    {
                        "candidate_id": str(candidate.id),
                        "variants": [{"platform": "youtube_shorts"}],
                    }
                ]
            },
        )
    )
    db_session.commit()
    queue = type("FakeQueue", (), {"enqueue": Mock()})()

    with (
        patch("api.routers.jobs.check_match_quota") as quota,
        patch("api.routers.jobs.queue_for", return_value=queue) as queue_for,
    ):
        retried = retry_job(job.id, tenant, db_session)

    assert retried.id == str(job.id)
    assert retried.status == "retrying"
    quota.assert_called_once()
    assert queue_for.call_args.args == ("render-cpu",)
    assert queue.enqueue.call_args.args[0] == "workers.render_worker.execute_render_job"


def test_duplicate_in_flight_job_is_returned_only_after_quota_check(db_session: Session):
    from starlette.requests import Request

    from api.routers.jobs import JobCreate, create_job

    job, _, _ = _make_render_rows(db_session, platform="long_form")
    tenant = db_session.get(Tenant, job.tenant_id)
    assert tenant is not None
    upload = db_session.get(Upload, job.upload_id)
    assert upload is not None
    job.status = "running"
    db_session.commit()
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/jobs",
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "query_string": b"",
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )

    with (
        patch("api.routers.jobs.check_match_quota") as quota,
        patch("api.routers.jobs.queue_for") as queue_for,
    ):
        response = create_job(
            request,
            JobCreate(upload_id=upload.id, intent=job.intent),
            tenant,
            db_session,
        )

    assert response.id == str(job.id)
    quota.assert_called_once()
    queue_for.assert_not_called()


def test_summary_intent_rejects_unsupported_minutes():
    from api.routers.jobs import JobCreate

    with pytest.raises(ValidationError, match="summary intent"):
        JobCreate(upload_id=uuid.uuid4(), intent="analyze_summary_15")


def test_summary_intent_accepts_four_minutes():
    from api.routers.jobs import JobCreate

    request = JobCreate(upload_id=uuid.uuid4(), intent="analyze_summary_4")
    assert request.intent == "analyze_summary_4"
@pytest.mark.parametrize(
    ("filename", "content_type"),
    [
        ("match.mp4", "video/mp4"),
        ("match.mov", "video/quicktime"),
        ("match.mkv", "video/x-matroska"),
    ],
)
def test_upload_contract_accepts_supported_video_type(filename: str, content_type: str):
    from api.routers.uploads import PresignRequest

    request = PresignRequest(
        filename=filename,
        content_type=content_type,
        size_bytes=1024,
    )
    assert request.content_type == content_type


def test_upload_contract_rejects_type_extension_mismatch():
    from api.routers.uploads import PresignRequest

    with pytest.raises(ValidationError, match="must match"):
        PresignRequest(
            filename="match.mov",
            content_type="video/mp4",
            size_bytes=1024,
        )


def test_upload_completion_failure_persists_visible_error(db_session: Session):
    from fastapi import HTTPException

    from api.routers.uploads import mark_complete

    job, _, _ = _make_render_rows(db_session, platform="long_form")
    upload = db_session.get(Upload, job.upload_id)
    tenant = db_session.get(Tenant, job.tenant_id)
    assert upload is not None
    assert tenant is not None
    upload.status = "pending"
    db_session.commit()

    with (
        patch("api.services.r2.head_object", return_value=None),
        pytest.raises(HTTPException) as error,
    ):
        mark_complete(upload.id, tenant, db_session)

    db_session.refresh(upload)
    assert error.value.status_code == 422
    assert upload.status == "failed"
    assert "not found in storage" in upload.upload_metadata["error"]


def test_worker_entrypoint_consumes_render_cpu_queue(tmp_path: Path):
    rq = tmp_path / "rq"
    captured_args = tmp_path / "rq-args"
    rq.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$RQ_ARGS"\n')
    rq.chmod(0o755)
    worker_entrypoint = Path(__file__).resolve().parents[2] / "start-worker.sh"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "REDIS_URL": "redis://example.test/0",
        "RQ_ARGS": str(captured_args),
    }

    subprocess.run(["sh", str(worker_entrypoint)], check=True, env=env)

    assert captured_args.read_text().splitlines() == [
        "worker",
        "--url",
        "redis://example.test/0",
        "q:render-cpu",
        "q:cv",
        "q:llm",
        "q:export",
    ]
