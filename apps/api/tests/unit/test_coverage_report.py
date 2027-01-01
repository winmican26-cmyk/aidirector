from api.services.coverage_report import build_coverage_report

def test_coverage_report_counts_ready_and_uncovered():
    view = {
        "job_id": "job-1", "status": "succeeded",
        "scenes": [{"event_type": "goal"}, {"event_type": "goal"}, {"event_type": "foul"}],
        "candidates": [{"id": "c1", "start_s": 0, "end_s": 10}, {"id": "c2", "start_s": 5, "end_s": 15}, {"id": "c3", "start_s": 20, "end_s": 30}],
        "variants": [{"id": "v1"}],
        "render_jobs": [{"id": "r1", "candidate_id": "c1"}, {"id": "r2", "candidate_id": "c2"}],
        "render_outputs": [{"id": "o1", "render_job_id": "r1"}],
        "exports": [{"id": "e1", "render_output_id": "o1", "export_status": "uploaded"}],
        "upload": {"duration_s": 100},
    }
    report = build_coverage_report(view)
    assert report["ready_candidates"] == 1
    assert [u["candidate_id"] for u in report["uncovered_candidates"]] == ["c2", "c3"]
    assert report["candidate_timeline_covered_s"] == 25
    assert report["timeline_coverage_pct"] == 25.0
    assert report["scene_event_types"] == {"foul": 1, "goal": 2}


def test_coverage_report_exposes_persisted_per_type_drops_and_summary_plan():
    view = {
        "job": {"id": "job-coverage", "status": "succeeded"},
        "upload": {"duration_s": 1200},
        "scenes": [],
        "candidates": [],
        "render_jobs": [],
        "render_outputs": [],
        "exports": [],
        "director_plan": {
            "event_coverage": {
                "short_form": {
                    "maximum_clips": 6,
                    "detected_events": [
                        {"candidate_id": "goal-1", "event_type": "goal", "start_s": 10, "end_s": 20},
                        {"candidate_id": "save-1", "event_type": "save", "start_s": 30, "end_s": 40},
                    ],
                    "included_events": [
                        {"candidate_id": "goal-1", "event_type": "goal", "start_s": 10, "end_s": 20},
                    ],
                    "dropped_events": [
                        {
                            "candidate_id": "save-1",
                            "event_type": "save",
                            "start_s": 30,
                            "end_s": 40,
                            "reason": "short-form cap reserved for goals",
                        },
                    ],
                },
                "long_form": {
                    "maximum_outputs": 2,
                    "target_duration_s": 600,
                    "detected_events": [
                        {"candidate_id": "goal-1", "event_type": "goal", "start_s": 10, "end_s": 20},
                        {"candidate_id": "save-1", "event_type": "save", "start_s": 30, "end_s": 40},
                    ],
                    "included_events": [
                        {"candidate_id": "goal-1", "event_type": "goal", "start_s": 10, "end_s": 20},
                        {"candidate_id": "save-1", "event_type": "save", "start_s": 30, "end_s": 40},
                    ],
                    "dropped_events": [],
                },
            }
        },
    }

    report = build_coverage_report(view)

    assert report["job_id"] == "job-coverage"
    short_form = report["event_coverage"]["short_form"]
    assert (short_form["detected"], short_form["included"], short_form["dropped"]) == (2, 1, 1)
    assert short_form["detected_by_type"] == {"goal": 1, "save": 1}
    assert short_form["dropped_events"][0]["reason"] == "short-form cap reserved for goals"
    long_form = report["event_coverage"]["long_form"]
    assert long_form["target_duration_s"] == 600
    assert long_form["included_by_type"] == {"goal": 1, "save": 1}
