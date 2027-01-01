from types import SimpleNamespace

from api.services.pipeline_stages import set_pipeline_stage


def test_pipeline_stage_state_is_persistable_without_discarding_render_timings():
    job = SimpleNamespace(pipeline_timing={"render_count": 3})

    set_pipeline_stage(job, "analysis", "running")
    set_pipeline_stage(
        job,
        "analysis",
        "failed",
        error="detector unavailable",
        details={"detected_candidates": 0},
    )

    assert job.pipeline_timing["render_count"] == 3
    stage = job.pipeline_timing["stages"]["analysis"]
    assert stage["status"] == "failed"
    assert stage["error"] == "detector unavailable"
    assert stage["details"] == {"detected_candidates": 0}
    assert stage["started_at"]
    assert stage["finished_at"]
