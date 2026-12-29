from api.services.coverage_report import build_coverage_report

def test_coverage_report_counts_ready_and_uncovered():
    view = {
        "job_id": "job-1", "status": "succeeded",
        "scenes": [{"event_type": "goal"}, {"event_type": "goal"}, {"event_type": "foul"}],
        "candidates": [{"id": "c1", "start_s": 0, "end_s": 10}, {"id": "c2", "start_s": 5, "end_s": 15}, {"id": "c3", "start_s": 20, "end_s": 30}],
        "variants": [{"id": "v1"}],
        "render_jobs": [{"id": "r1", "candidate_id": "c1"}, {"id": "r2", "candidate_id": "c2"}],
        "render_outputs": [{"id": "o1", "render_job_id": "r1"}],
        "exports": [{"id": "e1"}],
        "upload": {"duration_s": 100},
    }
    report = build_coverage_report(view)
    assert report["ready_candidates"] == 1
    assert [u["candidate_id"] for u in report["uncovered_candidates"]] == ["c2", "c3"]
    assert report["candidate_timeline_covered_s"] == 25
    assert report["timeline_coverage_pct"] == 25.0
    assert report["scene_event_types"] == {"foul": 1, "goal": 2}
