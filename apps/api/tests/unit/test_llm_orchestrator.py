"""DeepSeek is the main LLM orchestrator by default.

Covers model/key resolution (direct DeepSeek, OpenRouter fallback,
OpenRouter ids, legacy Claude) and the unified chat call.
"""
from __future__ import annotations

import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from api.services.llm_orchestrator import (
    DEFAULT_ORCHESTRATOR_MODEL,
    is_orchestrator_configured,
    orchestrator_chat,
    orchestrator_model_name,
    resolve_orchestrator,
)


def _settings(**kw):
    base = {
        "orchestrator_model": "deepseek-chat",
        "deepseek_api_key": "",
        "openrouter_api_key": "",
        "anthropic_api_key": "",
    }
    base.update(kw)
    return SimpleNamespace(**base)


class TestResolve:
    def test_default_is_deepseek_chat_direct(self):
        assert DEFAULT_ORCHESTRATOR_MODEL == "deepseek-chat"
        target = resolve_orchestrator(_settings(deepseek_api_key="sk-ds"))
        assert target.provider == "deepseek"
        assert target.model == "deepseek-chat"
        assert target.base_url == "https://api.deepseek.com"
        assert target.api_key == "sk-ds"

    def test_bare_deepseek_falls_back_to_openrouter(self):
        target = resolve_orchestrator(_settings(openrouter_api_key="sk-or"))
        assert target.provider == "openrouter"
        assert target.model == "deepseek/deepseek-chat"
        assert target.base_url == "https://openrouter.ai/api/v1"

    def test_vendor_model_uses_openrouter(self):
        target = resolve_orchestrator(
            _settings(orchestrator_model="deepseek/deepseek-v3.2", openrouter_api_key="sk-or")
        )
        assert target.provider == "openrouter"
        assert target.model == "deepseek/deepseek-v3.2"

    def test_claude_model_keeps_anthropic_path(self):
        target = resolve_orchestrator(
            _settings(orchestrator_model="claude-sonnet-4-6", anthropic_api_key="sk-ant")
        )
        assert target.provider == "anthropic"
        assert target.base_url is None

    def test_no_key_raises_and_reports_unconfigured(self):
        with pytest.raises(RuntimeError):
            resolve_orchestrator(_settings())
        assert is_orchestrator_configured(_settings()) is False
        assert is_orchestrator_configured(_settings(deepseek_api_key="sk-ds")) is True

    def test_model_name_for_persistence(self):
        assert orchestrator_model_name(_settings(deepseek_api_key="sk-ds")) == "deepseek-chat"
        assert (
            orchestrator_model_name(_settings(openrouter_api_key="sk-or"))
            == "deepseek/deepseek-chat"
        )


class TestChat:
    def test_openai_compatible_path_returns_text(self):
        fake_openai = types.ModuleType("openai")
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value.choices = [
            SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))
        ]
        fake_openai.OpenAI = MagicMock(return_value=mock_client)

        with patch.dict(sys.modules, {"openai": fake_openai}):
            text = orchestrator_chat(
                _settings(deepseek_api_key="sk-ds"),
                [{"role": "user", "content": "hi"}],
                max_tokens=64,
            )

        assert text == '{"ok": true}'
        kwargs = mock_client.chat.completions.create.call_args.kwargs
        assert kwargs["model"] == "deepseek-chat"
        assert kwargs["messages"] == [{"role": "user", "content": "hi"}]
        assert fake_openai.OpenAI.call_args.kwargs["base_url"] == "https://api.deepseek.com"

    def test_system_prompt_prepended_for_openai_path(self):
        fake_openai = types.ModuleType("openai")
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value.choices = [
            SimpleNamespace(message=SimpleNamespace(content="done"))
        ]
        fake_openai.OpenAI = MagicMock(return_value=mock_client)

        with patch.dict(sys.modules, {"openai": fake_openai}):
            orchestrator_chat(
                _settings(deepseek_api_key="sk-ds"),
                [{"role": "user", "content": "hi"}],
                system="be brief",
            )

        messages = mock_client.chat.completions.create.call_args.kwargs["messages"]
        assert messages[0] == {"role": "system", "content": "be brief"}
        assert messages[1]["role"] == "user"
