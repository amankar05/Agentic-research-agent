"""LLM client abstractions, HTTP adapters (OpenAI, Gemini, Anthropic), and JSON validation."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from typing import Any, Callable

import requests

from agent_cli.models import AgentConfig

GEMINI_API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"
ANTHROPIC_MESSAGES_ENDPOINT = "https://api.anthropic.com/v1/messages"
TRANSIENT_HTTP_STATUSES = {429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    """Raised when an LLM API request fails."""


class LLMResponseFormatError(LLMError):
    """Raised when the LLM returns unparseable or schema-invalid output."""


class LLMClient(ABC):
    """Abstract interface for text/JSON completion backends."""

    @abstractmethod
    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = False,
    ) -> str:
        """Return the model's completion text for the given prompts."""


def _post_json_with_retry(
    *,
    session: requests.Session,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_seconds: float,
    provider_label: str,
    max_retries: int = 2,
    backoff_seconds: float = 0.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """POST JSON payload with bounded retries for transient HTTP/network failures."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = session.post(url, headers=headers, json=payload, timeout=timeout_seconds)
            if resp.status_code in TRANSIENT_HTTP_STATUSES and attempt < max_retries:
                sleep_fn(backoff_seconds * (2**attempt))
                continue
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                raise LLMError(f"{provider_label} returned non-object JSON payload.")
            return data
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_exc = exc
            if attempt < max_retries:
                sleep_fn(backoff_seconds * (2**attempt))
                continue
            raise LLMError(f"{provider_label} request failed after retries: {exc}") from exc
        except requests.RequestException as exc:
            raise LLMError(f"{provider_label} request failed: {exc}") from exc
        except ValueError as exc:
            raise LLMError(f"{provider_label} returned non-JSON response: {exc}") from exc

    raise LLMError(f"{provider_label} request failed: {last_exc}")


class OpenAICompatibleClient(LLMClient):
    """HTTP adapter for OpenAI and OpenAI-compatible chat completion APIs."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 30.0,
        session: requests.Session | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()
        self.sleep_fn = sleep_fn

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = False,
    ) -> str:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        try:
            data = _post_json_with_retry(
                session=self.session,
                url=url,
                headers=headers,
                payload=payload,
                timeout_seconds=self.timeout_seconds,
                provider_label="OpenAI-compatible API",
                sleep_fn=self.sleep_fn,
            )
        except LLMError as exc:
            if json_mode and "400" in str(exc):
                # Some OpenAI-compatible servers reject response_format; retry once without it.
                payload.pop("response_format", None)
                data = _post_json_with_retry(
                    session=self.session,
                    url=url,
                    headers=headers,
                    payload=payload,
                    timeout_seconds=self.timeout_seconds,
                    provider_label="OpenAI-compatible API",
                    sleep_fn=self.sleep_fn,
                )
            else:
                raise

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected OpenAI-compatible response shape: {data}") from exc

        if not isinstance(content, str) or not content.strip():
            raise LLMError("OpenAI-compatible API returned an empty completion.")
        return content


class GeminiClient(LLMClient):
    """HTTP adapter for the Google Gemini generateContent REST API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        session: requests.Session | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()
        self.sleep_fn = sleep_fn

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = False,
    ) -> str:
        url = f"{GEMINI_API_ROOT}/{self.model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }
        generation_config: dict[str, Any] = {"temperature": 0.2}
        if json_mode:
            generation_config["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": generation_config,
        }

        data = _post_json_with_retry(
            session=self.session,
            url=url,
            headers=headers,
            payload=payload,
            timeout_seconds=self.timeout_seconds,
            provider_label="Gemini API",
            sleep_fn=self.sleep_fn,
        )

        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(str(part.get("text", "")) for part in parts if isinstance(part, dict))
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected Gemini response shape: {data}") from exc

        if not text.strip():
            raise LLMError("Gemini API returned an empty completion.")
        return text


class AnthropicClient(LLMClient):
    """HTTP adapter for the Anthropic Messages REST API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        session: requests.Session | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()
        self.sleep_fn = sleep_fn

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = False,
    ) -> str:
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        effective_user = (
            f"{user_prompt}\n\nReturn ONLY valid JSON without extra commentary."
            if json_mode
            else user_prompt
        )
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 2048,
            "temperature": 0.2,
            "system": system_prompt,
            "messages": [{"role": "user", "content": effective_user}],
        }

        data = _post_json_with_retry(
            session=self.session,
            url=ANTHROPIC_MESSAGES_ENDPOINT,
            headers=headers,
            payload=payload,
            timeout_seconds=self.timeout_seconds,
            provider_label="Anthropic API",
            sleep_fn=self.sleep_fn,
        )

        try:
            blocks = data["content"]
            text = "".join(
                str(block.get("text", ""))
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
        except (KeyError, TypeError) as exc:
            raise LLMError(f"Unexpected Anthropic response shape: {data}") from exc

        if not text.strip():
            raise LLMError("Anthropic API returned an empty completion.")
        return text


def create_llm_client(config: AgentConfig) -> LLMClient:
    """Instantiate the configured LLMClient from AgentConfig."""
    if config.llm_provider == "openai":
        return OpenAICompatibleClient(
            api_key=config.llm_api_key,
            model=config.llm_model,
            base_url=config.llm_base_url or "https://api.openai.com/v1",
            timeout_seconds=config.request_timeout_seconds,
        )
    if config.llm_provider == "gemini":
        return GeminiClient(
            api_key=config.llm_api_key,
            model=config.llm_model,
            timeout_seconds=config.request_timeout_seconds,
        )
    if config.llm_provider == "anthropic":
        return AnthropicClient(
            api_key=config.llm_api_key,
            model=config.llm_model,
            timeout_seconds=config.request_timeout_seconds,
        )
    raise LLMError(f"Unsupported LLM provider: {config.llm_provider}")


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from raw LLM text, tolerating markdown code fences."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMResponseFormatError(
                f"Expected a JSON object from LLM, got: {raw_text[:200]!r}"
            )
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMResponseFormatError(f"Invalid JSON from LLM: {exc}") from exc

    if not isinstance(parsed, dict):
        raise LLMResponseFormatError(
            f"Expected JSON object from LLM, got {type(parsed).__name__}."
        )
    return parsed


def complete_json(
    client: LLMClient,
    *,
    system_prompt: str,
    user_prompt: str,
    required_keys: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Request JSON from the LLM and perform one repair attempt if formatting fails."""
    raw = client.complete(system_prompt=system_prompt, user_prompt=user_prompt, json_mode=True)
    last_error: Exception | None = None

    for attempt in range(2):
        try:
            obj = extract_json_object(raw)
            missing = [key for key in required_keys if key not in obj]
            if missing:
                raise LLMResponseFormatError(f"Missing required JSON keys: {missing}")
            return obj
        except LLMResponseFormatError as exc:
            last_error = exc
            if attempt == 1:
                break
            repair_prompt = (
                "Your previous output failed JSON validation.\n"
                f"Error: {exc}\n"
                f"Required top-level keys: {list(required_keys)}\n"
                f"Previous output:\n{raw}\n\n"
                "Return ONLY a single valid JSON object fixing the error."
            )
            raw = client.complete(
                system_prompt="You repair malformed JSON into valid strict JSON.",
                user_prompt=repair_prompt,
                json_mode=True,
            )

    raise LLMResponseFormatError(f"Failed to obtain valid JSON from LLM: {last_error}")
