"""Regression test: the Adaptive Director Agent learning loop must actually
run in the real pipeline.

`api.services.correction_aggregator` (few-shot examples built from past
DirectorPlan corrections) existed but nothing in the real, deployed worker
path (`workers.scene_analysis_worker._run_director_agent`) ever called it —
the function built a plain prompt with no memory of past corrections. This
test locks in that the wiring stays in place.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from workers.scene_analysis_worker import _run_director_agent


def _fake_anthropic_message(selected_clips):
    import json

    block = MagicMock()
    block.text = json.dumps({"selected_clips": selected_clips})
    message = MagicMock()
    message.content = [block]
    return message


class TestDirectorAgentFewShot:
    def test_few_shot_snippet_is_appended_when_tenant_id_given(self):
        candidates = [{"candidate_id": "c1", "fi_score": 9.0}]

        with patch("workers.scene_analysis_worker.get_settings") as mock_settings, patch(
            "workers.scene_analysis_worker.SessionLocal"
        ) as mock_session_local, patch(
            "api.services.correction_aggregator.get_few_shot_prompt_snippet",
            return_value="[Learning from past corrections]\nprefer fast pacing",
        ) as mock_snippet, patch("anthropic.Anthropic") as mock_anthropic_cls:
            mock_settings.return_value.anthropic_api_key = "sk-test"
            mock_session_local.return_value.__enter__.return_value = MagicMock()

            mock_client = MagicMock()
            mock_client.messages.create.return_value = _fake_anthropic_message(candidates)
            mock_anthropic_cls.return_value = mock_client

            _run_director_agent(
                "job-1", candidates, log=MagicMock(), content_type="football", tenant_id="tenant-1"
            )

            mock_snippet.assert_called_once()
            assert mock_snippet.call_args.kwargs["tenant_id"] == "tenant-1"

            sent_messages = mock_client.messages.create.call_args.kwargs["messages"]
            assert sent_messages[0]["role"] == "user"
            assert "past corrections" in sent_messages[0]["content"]
            assert sent_messages[-1]["role"] == "user"
            # Roles must alternate for the Anthropic Messages API.
            roles = [m["role"] for m in sent_messages]
            assert all(roles[i] != roles[i + 1] for i in range(len(roles) - 1))

    def test_no_tenant_id_skips_few_shot_lookup(self):
        candidates = [{"candidate_id": "c1", "fi_score": 9.0}]

        with patch("workers.scene_analysis_worker.get_settings") as mock_settings, patch(
            "api.services.correction_aggregator.get_few_shot_prompt_snippet"
        ) as mock_snippet, patch("anthropic.Anthropic") as mock_anthropic_cls:
            mock_settings.return_value.anthropic_api_key = "sk-test"
            mock_client = MagicMock()
            mock_client.messages.create.return_value = _fake_anthropic_message(candidates)
            mock_anthropic_cls.return_value = mock_client

            _run_director_agent("job-1", candidates, log=MagicMock(), content_type="football")

            mock_snippet.assert_not_called()
            sent_messages = mock_client.messages.create.call_args.kwargs["messages"]
            assert len(sent_messages) == 1

    def test_few_shot_lookup_failure_does_not_block_plan_generation(self):
        candidates = [{"candidate_id": "c1", "fi_score": 9.0}]

        with patch("workers.scene_analysis_worker.get_settings") as mock_settings, patch(
            "workers.scene_analysis_worker.SessionLocal", side_effect=RuntimeError("db down")
        ), patch("anthropic.Anthropic") as mock_anthropic_cls:
            mock_settings.return_value.anthropic_api_key = "sk-test"
            mock_client = MagicMock()
            mock_client.messages.create.return_value = _fake_anthropic_message(candidates)
            mock_anthropic_cls.return_value = mock_client

            result = _run_director_agent(
                "job-1", candidates, log=MagicMock(), content_type="football", tenant_id="tenant-1"
            )

            assert result.get("selected_clips") == candidates
