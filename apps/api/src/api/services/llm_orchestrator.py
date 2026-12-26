"""Main LLM orchestrator client — DeepSeek by default.

Single source of truth for *which* model drives the Director Agent and
every other LLM decision in the application. All call sites (Modal
director workers, the RQ scene-analysis worker) go through here instead
of hardcoding a provider/model:

  * ``orchestrator_model = "deepseek-chat"`` (default) → direct DeepSeek
    API (``DEEPSEEK_API_KEY``, https://api.deepseek.com). Falls back to
    OpenRouter as ``deepseek/deepseek-chat`` when only
    ``OPENROUTER_API_KEY`` is set.
  * ``orchestrator_model = "deepseek/deepseek-v3.2"`` (any ``vendor/id``)
    → OpenRouter (``OPENROUTER_API_KEY``).
  * ``orchestrator_model = "claude-..."`` → legacy Anthropic Messages API
    (``ANTHROPIC_API_KEY``), kept for compatibility / vision fallback.

Vision note: ``deepseek-chat`` is text-only. Frame-level vision event
detection stays on Claude when ``ANTHROPIC_API_KEY`` is present (see
``football_pipeline/claude_intelligence.py``); the orchestrator above
owns all text reasoning: director plans, enrichment, captions, query
interpretation, and render plans.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_ORCHESTRATOR_MODEL = "deepseek-chat"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


@dataclass(frozen=True)
class OrchestratorTarget:
    """Resolved provider/model/key/base_url for one orchestrator call."""

    provider: str  # "deepseek" | "openrouter" | "anthropic"
    model: str  # wire model id sent to the provider
    api_key: str
    base_url: str | None  # None for the Anthropic SDK


def _setting(settings, name: str) -> str:
    return (getattr(settings, name, "") or "").strip()


def resolve_orchestrator(settings, model: str | None = None) -> OrchestratorTarget:
    """Resolve ``model`` (or ``settings.orchestrator_model``) to a target.

    Raises RuntimeError when the required API key is not configured.
    """
    wanted = (model or _setting(settings, "orchestrator_model") or DEFAULT_ORCHESTRATOR_MODEL).strip()

    if wanted.startswith("claude-"):
        key = _setting(settings, "anthropic_api_key")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY not set")
        return OrchestratorTarget("anthropic", wanted, key, None)

    if "/" in wanted:  # e.g. "deepseek/deepseek-v3.2" — OpenRouter id
        key = _setting(settings, "openrouter_api_key")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY not set")
        return OrchestratorTarget("openrouter", wanted, key, OPENROUTER_BASE_URL)

    if wanted.startswith("deepseek"):
        direct_key = _setting(settings, "deepseek_api_key")
        if direct_key:
            return OrchestratorTarget("deepseek", wanted, direct_key, DEEPSEEK_BASE_URL)
        router_key = _setting(settings, "openrouter_api_key")
        if router_key:
            # Bare direct-API id ("deepseek-chat") maps to the equivalent
            # OpenRouter id ("deepseek/deepseek-chat").
            return OrchestratorTarget(
                "openrouter", f"deepseek/{wanted}", router_key, OPENROUTER_BASE_URL
            )
        raise RuntimeError("DEEPSEEK_API_KEY (or OPENROUTER_API_KEY) not set")

    # Unknown bare id: treat as a direct DeepSeek-compatible model if a
    # DeepSeek key exists, else OpenRouter.
    direct_key = _setting(settings, "deepseek_api_key")
    if direct_key:
        return OrchestratorTarget("deepseek", wanted, direct_key, DEEPSEEK_BASE_URL)
    router_key = _setting(settings, "openrouter_api_key")
    if router_key:
        return OrchestratorTarget("openrouter", wanted, router_key, OPENROUTER_BASE_URL)
    raise RuntimeError("DEEPSEEK_API_KEY (or OPENROUTER_API_KEY) not set")


def orchestrator_model_name(settings, model: str | None = None) -> str:
    """Wire model id for persistence/logging (e.g. ``director_plans.model``)."""
    return resolve_orchestrator(settings, model).model


def is_orchestrator_configured(settings) -> bool:
    try:
        resolve_orchestrator(settings)
        return True
    except RuntimeError:
        return False


def orchestrator_chat(
    settings,
    messages: list[dict],
    *,
    max_tokens: int = 2048,
    system: str | None = None,
    model: str | None = None,
) -> str:
    """One orchestrator completion; returns the assistant text.

    ``messages`` uses the OpenAI shape (``{"role", "content"}`` with str
    content); for Anthropic the optional ``system`` is split out and the
    remaining messages are passed through unchanged.
    """
    target = resolve_orchestrator(settings, model)

    if target.provider == "anthropic":
        import anthropic

        client = anthropic.Anthropic(api_key=target.api_key)
        kwargs: dict = {
            "model": target.model,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        if system:
            kwargs["system"] = system
        message = client.messages.create(**kwargs)
        parts = [getattr(b, "text", "") for b in message.content if hasattr(b, "text")]
        return "".join(parts).strip()

    import openai

    client = openai.OpenAI(api_key=target.api_key, base_url=target.base_url)
    wire_messages = ([{"role": "system", "content": system}] if system else []) + list(messages)
    completion = client.chat.completions.create(
        model=target.model,
        max_tokens=max_tokens,
        messages=wire_messages,
    )
    return (completion.choices[0].message.content or "").strip()
