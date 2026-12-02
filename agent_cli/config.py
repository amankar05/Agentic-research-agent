"""Environment configuration loader with lightweight .env support."""

from __future__ import annotations

import os
from pathlib import Path

from agent_cli.models import AgentConfig, FailureMode

DEFAULT_GOAL = "Research and summarize the top 3 developments in AI agents from the last week"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_ANTHROPIC_MODEL = "claude-3-5-haiku-latest"


class ConfigError(ValueError):
    """Raised when required configuration or API credentials are missing or invalid."""


def load_dotenv(dotenv_path: Path = Path(".env")) -> None:
    """Load key=value pairs from a local .env file without overriding process env vars."""
    if not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _resolve_llm_settings(
    provider_override: str | None,
    model_override: str | None,
) -> tuple[str, str, str, str | None]:
    """Determine provider, model, API key, and optional base URL from environment."""
    provider = (provider_override or os.environ.get("LLM_PROVIDER", "")).strip().lower()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    gemini_key = (
        os.environ.get("GEMINI_API_KEY", "").strip()
        or os.environ.get("GOOGLE_API_KEY", "").strip()
    )
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()

    if not provider:
        if openai_key:
            provider = "openai"
        elif gemini_key:
            provider = "gemini"
        elif anthropic_key:
            provider = "anthropic"

    if provider == "openai":
        if not openai_key:
            raise ConfigError(
                "OPENAI_API_KEY is missing. Export OPENAI_API_KEY (or set GEMINI_API_KEY / "
                "ANTHROPIC_API_KEY) or add it to .env. See .env.example."
            )
        model = model_override or os.environ.get("LLM_MODEL") or DEFAULT_OPENAI_MODEL
        base_url = os.environ.get("OPENAI_BASE_URL") or DEFAULT_OPENAI_BASE_URL
        return provider, model, openai_key, base_url.rstrip("/")

    if provider == "gemini":
        if not gemini_key:
            raise ConfigError(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is missing. Export GEMINI_API_KEY "
                "or add it to .env. See .env.example."
            )
        model = model_override or os.environ.get("LLM_MODEL") or DEFAULT_GEMINI_MODEL
        return provider, model, gemini_key, None

    if provider == "anthropic":
        if not anthropic_key:
            raise ConfigError(
                "ANTHROPIC_API_KEY is missing. Export ANTHROPIC_API_KEY "
                "or add it to .env. See .env.example."
            )
        model = model_override or os.environ.get("LLM_MODEL") or DEFAULT_ANTHROPIC_MODEL
        return provider, model, anthropic_key, None

    if not provider:
        raise ConfigError(
            "No LLM API key found. Set OPENAI_API_KEY, GEMINI_API_KEY, or ANTHROPIC_API_KEY "
            "in your environment or .env file (see .env.example)."
        )

    raise ConfigError(
        f"Unsupported LLM_PROVIDER '{provider}'. Supported values are 'openai', 'gemini', and 'anthropic'."
    )


def build_config(
    *,
    goal: str | None = None,
    simulate_failure: bool = False,
    failure_mode: FailureMode = "mixed",
    provider: str | None = None,
    model: str | None = None,
    output_dir: Path = Path("outputs"),
    max_retries: int = 2,
    verbose: bool = False,
) -> AgentConfig:
    """Build and validate an AgentConfig from CLI args and environment variables."""
    load_dotenv()
    resolved_goal = (goal or "").strip() or DEFAULT_GOAL
    llm_provider, llm_model, llm_api_key, llm_base_url = _resolve_llm_settings(
        provider_override=provider,
        model_override=model,
    )
    tavily_key = os.environ.get("TAVILY_API_KEY", "").strip() or None
    serper_key = os.environ.get("SERPER_API_KEY", "").strip() or None

    return AgentConfig(
        goal=resolved_goal,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_api_key=llm_api_key,
        llm_base_url=llm_base_url,
        tavily_api_key=tavily_key,
        serper_api_key=serper_key,
        simulate_failure=simulate_failure,
        failure_mode=failure_mode,
        max_retries=max(0, max_retries),
        output_dir=output_dir,
        verbose=verbose,
    )

