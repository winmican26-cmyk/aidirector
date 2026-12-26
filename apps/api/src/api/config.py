from functools import lru_cache
import json
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


# In the repository this resolves to the workspace root. The production image
# uses /app/src/api, so there is no fourth parent; environment variables are
# injected by the container in that layout.
_CONFIG_PATH = Path(__file__).resolve()
_REPO_ROOT = _CONFIG_PATH.parents[4] if len(_CONFIG_PATH.parents) > 4 else Path("/app")
_WORKSPACE_ENV = _REPO_ROOT / ".env.local"


class Settings(BaseSettings):
    # Resolve the workspace env file from the module location so the API gets
    # the same configuration whether launched from the repo root or apps/api.
    model_config = SettingsConfigDict(env_file=str(_WORKSPACE_ENV), extra="ignore")

    env: Literal["development", "staging", "production"] = "development"

    database_url: str = ""
    redis_url: str = ""

    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    r2_public_base_url: str = ""
    app_base_url: str = "http://localhost:3000"

    firebase_project_id: str = ""

    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_meter_asr_minutes: str = ""
    stripe_meter_gpu_seconds: str = ""
    stripe_meter_export_count: str = ""
    stripe_price_pro: str = ""
    stripe_price_studio: str = ""

    # Keep this as a scalar so settings sources never JSON-decode it before
    # we can normalize both Railway's common comma-separated input and a JSON
    # array. A malformed value here used to prevent API and worker startup.
    allowed_origins: str = "http://localhost:3000"

    @property
    def cors_allowed_origins(self) -> list[str]:
        raw = self.allowed_origins.strip()
        if not raw:
            return []
        if raw.startswith("["):
            parsed = json.loads(raw)
            if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
                raise ValueError("ALLOWED_ORIGINS must be a JSON array of URL strings")
            return [origin.strip() for origin in parsed if origin.strip()]
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    # Main LLM orchestrator (Director Agent + enrichment). DeepSeek by
    # default: "deepseek-chat"/"deepseek-reasoner" use the direct DeepSeek
    # API (DEEPSEEK_API_KEY); a "deepseek/..." id uses OpenRouter
    # (OPENROUTER_API_KEY). A "claude-..." id keeps the legacy Anthropic path.
    orchestrator_model: str = "deepseek-chat"
    anthropic_api_key: str = ""
    deepseek_api_key: str = ""
    deepgram_api_key: str = ""
    openrouter_api_key: str = ""

    sentry_dsn: str = ""
    logfire_token: str = ""

    # Shared secret for scraping /metrics in production (Prometheus scrape
    # config, not a user — Firebase ID tokens do not apply here). See api.deps
    # .require_metrics_access. Optional in dev/staging.
    metrics_token: str = ""

    provenance_signing_key_b64: str = ""
    provenance_key_id: str = "default-v1"

    # Feature flags (Sprint 2)
    ff_use_modal_workers: bool = False
    ff_enable_llm_enrichment: bool = False
    ff_enforce_quotas: bool = True
    ff_show_fixture_data: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
