from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

import server


def _demo_clip(candidate_key: str, event_type: str, caption: str, start_sec: float, event_family: str) -> dict:
    return {
        "candidate_key": candidate_key,
        "event_type": event_type,
        "event_family": event_family,
        "event_label": caption,
        "short_description": f"{caption} description",
        "timestamp_label": "10:00",
        "caption_text": caption,
        "final_render_rationale": f"Event {candidate_key} ({event_type})",
        "render_execution_rationale": f"Event {candidate_key} ({event_type})",
        "source_start_sec": start_sec,
        "source_end_sec": start_sec + 12.0,
        "export_priority_score": 0.9,
        "render_qc_score_v2": 0.9,
    }


def test_signup_session_and_billing_state_follow_authenticated_user():
    email = f"truth-pass-{uuid4().hex[:8]}@example.com"

    with TestClient(server.app) as client:
        signup = client.post(
            "/api/auth/signup",
            json={"email": email, "password": "truthpass123", "display_name": "Truth Pass"},
        )
        assert signup.status_code == 200
        signup_payload = signup.json()
        assert signup_payload["user"]["email"] == email
        assert signup_payload["user"]["plan"] == "FREE"
        assert signup_payload["user"]["credits_remaining"] == 20

        session = client.get("/api/auth/session")
        assert session.status_code == 200
        session_payload = session.json()
        assert session_payload["authenticated"] is True
        assert session_payload["user"]["email"] == email
        assert session_payload["user"]["plan"] == "FREE"

        billing_before = client.get("/api/billing/status")
        assert billing_before.status_code == 200
        assert billing_before.json()["credits_remaining"] == 20

        upgrade = client.get("/api/billing/success?tier=CREATOR&mock=true")
        assert upgrade.status_code == 200

        billing_after = client.get("/api/billing/status")
        billing_after_payload = billing_after.json()
        assert billing_after_payload["tier"] == "CREATOR"
        assert billing_after_payload["credits_remaining"] > 20
        assert billing_after_payload["user_id"] == email


def test_demo_query_endpoint_is_query_driven_and_not_generic_for_unrelated_prompts(monkeypatch):
    server._DEMO_QUERY_CACHE.clear()
    demo_clips = [
        _demo_clip("goal_001", "likely_goal_moment", "Opening goal", 120.0, "goal"),
        _demo_clip("goal_002", "likely_goal_moment", "Second goal", 360.0, "goal"),
        _demo_clip("goal_003", "likely_goal_moment", "Late goal", 720.0, "goal"),
        _demo_clip("save_001", "likely_save_like_aftermath", "Big save", 540.0, "save"),
        _demo_clip("save_002", "likely_save_like_aftermath", "Reflex stop", 880.0, "save"),
        _demo_clip("save_003", "likely_save_like_aftermath", "Low parry", 1040.0, "save"),
        _demo_clip("dribble_001", "likely_dribble_breakthrough", "Driving run", 610.0, "dribble"),
        _demo_clip("dribble_002", "likely_dribble_breakthrough", "Carry through midfield", 930.0, "dribble"),
        _demo_clip("dribble_003", "likely_dribble_breakthrough", "1v1 burst", 1180.0, "dribble"),
    ]

    monkeypatch.setattr(server, "_get_job_cache", lambda _job_id: {"job_id": "demo_90min"})
    monkeypatch.setattr(server, "_build_job_clips", lambda _job_id, _job: demo_clips)
    monkeypatch.setattr(server, "_load_review_artifacts", lambda _job: ({}, {}))

    with TestClient(server.app) as client:
        goals = client.post("/api/jobs/demo_90min/clip-query", json={"query": "all goals", "mode": "short"})
        saves = client.post("/api/jobs/demo_90min/clip-query", json={"query": "best saves", "mode": "short"})
        dribbles = client.post("/api/jobs/demo_90min/clip-query", json={"query": "dribbles", "mode": "short"})
        unrelated = client.post("/api/jobs/demo_90min/clip-query", json={"query": "bookings", "mode": "short"})

    assert goals.status_code == 200
    assert saves.status_code == 200
    assert unrelated.status_code == 200

    goal_keys = [item["candidate_key"] for item in goals.json()["results"]]
    save_keys = [item["candidate_key"] for item in saves.json()["results"]]
    dribble_keys = [item["candidate_key"] for item in dribbles.json()["results"]]

    assert goal_keys == ["goal_001", "goal_002", "goal_003"]
    assert save_keys == ["save_001", "save_002", "save_003"]
    assert dribble_keys == ["dribble_001", "dribble_002", "dribble_003"]
    assert goal_keys != save_keys
    assert dribble_keys != goal_keys
    assert unrelated.json()["results"] == []
    assert "No strong indexed clips matched this request" in unrelated.json()["summary"]["message"]
