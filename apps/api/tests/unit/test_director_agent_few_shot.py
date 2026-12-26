"""Regression test: the Adaptive Director Agent learning loop must actually
run in the real pipeline.

`api.services.correction_aggregator` (few-shot examples built from past
DirectorPlan corrections) existed but nothing in the real, deployed worker
path (`workers.scene_analysis_worker._run_director_agent`) ever called it —
the function built a plain prompt with no memory of past corrections. This
test locks in that the wiring stays in place.

The LLM call now goes through the main orchestrator
(`api.services.llm_orchestrator`, DeepSeek by default) instead of a
hardcoded Anthropic client.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from workers.scene_analysis_worker import _run_director_agent


def _orchestrator_response(selected_clips):
    return json.dumps({"selected_clips": selected_clips})


class TestDirectorAgentFewShot:
    def test_few_shot_snippet_is_appended_when_tenant_id_given(self):
        candidates = [{"candidate_id": "c1", "fi_score": 9.0}]

        with patch("workers.scene_analysis_worker.get_settings") as mock_settings, patch(
            "workers.scene_analysis_worker.SessionLocal"
        ) as mock_session_local, patch(
            "api.services.correction_aggregator.get_few_shot_prompt_snippet",
            return_value="[Learning from past corrections]\nprefer fast pacing",
        ) as mock_snippet, patch(
            "api.services.llm_orchestrator.is_orchestrator_configured", return_value=True
        ), patch(
            "api.services.llm_orchestrator.orchestrator_chat",
            return_value=_orchestrator_response(candidates),
        ) as mock_chat:
            mock_settings.return_value.deepseek_api_key = "sk-test"
            mock_session_local.return_value.__enter__.return_value = MagicMock()

            _run_director_agent(
                "job-1", candidates, log=MagicMock(), content_type="football", tenant_id="tenant-1"
            )

            mock_snippet.assert_called_once()
            assert mock_snippet.call_args.kwargs["tenant_id"] == "tenant-1"

            sent_messages = mock_chat.call_args.args[1]
            assert sent_messages[0]["role"] == "user"
            assert "past corrections" in sent_messages[0]["content"]
            assert sent_messages[-1]["role"] == "user"
            # Roles must alternate (Anthropic Messages API requirement; the
            # orchestrator helper passes messages through unchanged).
            roles = [m["role"] for m in sent_messages]
            assert all(roles[i] != roles[i + 1] for i in range(len(roles) - 1))

    def test_no_tenant_id_skips_few_shot_lookup(self):
        candidates = [{"candidate_id": "c1", "fi_score": 9.0}]

        with patch("workers.scene_analysis_worker.get_settings") as mock_settings, patch(
            "api.services.correction_aggregator.get_few_shot_prompt_snippet"
        ) as mock_snippet, patch(
            "api.services.llm_orchestrator.is_orchestrator_configured", return_value=True
        ), patch(
            "api.services.llm_orchestrator.orchestrator_chat",
            return_value=_orchestrator_response(candidates),
        ) as mock_chat:
            mock_settings.return_value.deepseek_api_key = "sk-test"

            _run_director_agent("job-1", candidates, log=MagicMock(), content_type="football")

            mock_snippet.assert_not_called()
            sent_messages = mock_chat.call_args.args[1]
            assert len(sent_messages) == 1

    def test_few_shot_lookup_failure_does_not_block_plan_generation(self):
        candidates = [{"candidate_id": "c1", "fi_score": 9.0}]

        with patch("workers.scene_analysis_worker.get_settings") as mock_settings, patch(
            "workers.scene_analysis_worker.SessionLocal", side_effect=RuntimeError("db down")
        ), patch(
            "api.services.llm_orchestrator.is_orchestrator_configured", return_value=True
        ), patch(
            "api.services.llm_orchestrator.orchestrator_chat",
            return_value=_orchestrator_response(candidates),
        ):
            mock_settings.return_value.deepseek_api_key = "sk-test"

            result = _run_director_agent(
                "job-1", candidates, log=MagicMock(), content_type="football", tenant_id="tenant-1"
            )

            assert result.get("selected_clips") == candidates
