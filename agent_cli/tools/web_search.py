"""Live web search tool supporting Tavily, Serper, and an explicit public fallback."""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlparse

import requests

from agent_cli.models import ToolResult
from agent_cli.tools.base import FailureSimulator, Tool, ToolContext

TAVILY_ENDPOINT = "https://api.tavily.com/search"
SERPER_ENDPOINT = "https://google.serper.dev/search"
HN_ALGOLIA_ENDPOINT = "https://hn.algolia.com/api/v1/search_by_date"


class InvalidSearchResponseError(ValueError):
    """Raised when a search backend returns malformed JSON or an unexpected schema."""


def _extract_domain(url: str) -> str:
    parsed = urlparse(url)
    return parsed.netloc.lower().removeprefix("www.") or "unknown"


def validate_and_normalize_results(
    raw_text: str,
    provider: str,
    max_results: int,
) -> list[dict[str, Any]]:
    """Parse raw JSON text and validate/normalize search result entries."""
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise InvalidSearchResponseError(f"Malformed JSON from {provider}: {exc}") from exc

    if not isinstance(payload, dict):
        raise InvalidSearchResponseError(
            f"Unexpected {provider} payload type: expected JSON object, got {type(payload).__name__}."
        )

    if provider == "tavily":
        raw_items = payload.get("results")
    elif provider == "serper":
        raw_items = payload.get("organic")
    elif provider == "hackernews_fallback":
        raw_items = payload.get("hits")
    else:
        raise InvalidSearchResponseError(f"Unknown search provider '{provider}'.")

    if not isinstance(raw_items, list):
        raise InvalidSearchResponseError(
            f"Unexpected {provider} schema: expected list of results, got {type(raw_items).__name__}."
        )

    normalized: list[dict[str, Any]] = []
    for item in raw_items[:max_results]:
        if not isinstance(item, dict):
            continue
        if provider == "tavily":
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            snippet = str(item.get("content") or "").strip()
            published_date = item.get("published_date")
        elif provider == "serper":
            title = str(item.get("title") or "").strip()
            url = str(item.get("link") or "").strip()
            snippet = str(item.get("snippet") or "").strip()
            published_date = item.get("date")
        else:  # hackernews_fallback
            title = str(item.get("title") or item.get("story_title") or "").strip()
            object_id = str(item.get("objectID") or "").strip()
            url = str(item.get("url") or f"https://news.ycombinator.com/item?id={object_id}").strip()
            snippet = str(item.get("story_text") or item.get("comment_text") or title).strip()
            published_date = item.get("created_at")

        if not title or not url:
            continue

        normalized.append(
            {
                "title": title,
                "url": url,
                "domain": _extract_domain(url),
                "snippet": snippet[:500],
                "published_date": published_date,
                "provider": provider,
            }
        )

    return normalized


class WebSearchTool(Tool):
    """Searches the live web using Tavily or Serper, with clear missing-key handling."""

    name = "web_search"
    description = (
        "Search the live web for recent news, articles, releases, and technical updates. "
        "Requires TAVILY_API_KEY or SERPER_API_KEY; falls back with an explicit warning if unset."
    )
    parameters_schema = {
        "query": "string (required) - focused search query",
        "max_results": "integer (optional, default 5, max 10) - number of results",
        "days": "integer (optional, default 7) - recency window in days",
        "provider_preference": "string (optional) - 'auto', 'tavily', 'serper', or 'public_fallback'",
    }

    def __init__(
        self,
        *,
        tavily_api_key: str | None = None,
        serper_api_key: str | None = None,
        timeout_seconds: float = 20.0,
        session: requests.Session | None = None,
        failure_simulator: FailureSimulator | None = None,
    ) -> None:
        self.tavily_api_key = tavily_api_key
        self.serper_api_key = serper_api_key
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()
        self.failure_simulator = failure_simulator

    def _choose_provider(self, preference: str) -> tuple[str, list[str]]:
        warnings: list[str] = []
        pref = preference.strip().lower()

        if pref == "public_fallback":
            warnings.append("Using unauthenticated Hacker News Algolia public fallback as requested.")
            return "hackernews_fallback", warnings

        if pref == "tavily" and self.tavily_api_key:
            return "tavily", warnings
        if pref == "serper" and self.serper_api_key:
            return "serper", warnings

        if self.tavily_api_key:
            return "tavily", warnings
        if self.serper_api_key:
            return "serper", warnings

        warnings.append(
            "Missing search API key (neither TAVILY_API_KEY nor SERPER_API_KEY is set). "
            "Falling back to unauthenticated Hacker News Algolia search API (narrower coverage). "
            "Set TAVILY_API_KEY or SERPER_API_KEY in .env for full live web search."
        )
        return "hackernews_fallback", warnings

    def _perform_http_request(
        self,
        provider: str,
        query: str,
        max_results: int,
        days: int,
    ) -> str:
        if provider == "tavily":
            resp = self.session.post(
                TAVILY_ENDPOINT,
                json={
                    "api_key": self.tavily_api_key,
                    "query": query,
                    "max_results": max_results,
                    "search_depth": "basic",
                    "topic": "news" if days <= 14 else "general",
                    "days": days,
                },
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            return resp.text

        if provider == "serper":
            headers = {
                "X-API-KEY": self.serper_api_key or "",
                "Content-Type": "application/json",
            }
            payload: dict[str, Any] = {"q": query, "num": max_results}
            if days <= 1:
                payload["tbs"] = "qdr:d"
            elif days <= 7:
                payload["tbs"] = "qdr:w"
            elif days <= 31:
                payload["tbs"] = "qdr:m"
            resp = self.session.post(
                SERPER_ENDPOINT,
                headers=headers,
                json=payload,
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            return resp.text

        # hackernews_fallback: real public JSON API scoped by recent unix timestamp
        cutoff_ts = int(time.time()) - max(1, days) * 86400
        resp = self.session.get(
            HN_ALGOLIA_ENDPOINT,
            params={
                "query": query,
                "tags": "story",
                "hitsPerPage": max_results,
                "numericFilters": f"created_at_i>{cutoff_ts}",
            },
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        return resp.text

    def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        """Run a live search query and validate normalized output."""
        started = time.perf_counter()
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult(
                tool_name=self.name,
                success=False,
                error="Missing required argument 'query' for web_search.",
                error_type="ValidationError",
                retryable=False,
            )

        try:
            max_results = max(1, min(10, int(args.get("max_results", 5))))
            days = max(1, min(365, int(args.get("days", 7))))
        except (TypeError, ValueError) as exc:
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=f"Invalid numeric parameter for web_search: {exc}",
                error_type="ValidationError",
                retryable=False,
            )

        preference = str(args.get("provider_preference") or "auto")
        provider, warnings = self._choose_provider(preference)

        try:
            corrupted = (
                self.failure_simulator.corrupt_raw_response_if_needed(self.name, attempt=1)
                if self.failure_simulator is not None
                else None
            )
            if corrupted is not None:
                raw_text = corrupted
                warnings.append("Injected corrupted response payload via --simulate-failure.")
            else:
                raw_text = self._perform_http_request(provider, query, max_results, days)

            results = validate_and_normalize_results(raw_text, provider, max_results)
        except InvalidSearchResponseError as exc:
            latency_ms = (time.perf_counter() - started) * 1000
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=str(exc),
                error_type="InvalidResponseError",
                retryable=True,
                provider_used=provider,
                warnings=warnings,
                latency_ms=latency_ms,
            )
        except requests.Timeout as exc:
            latency_ms = (time.perf_counter() - started) * 1000
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=f"Search request timed out after {self.timeout_seconds}s: {exc}",
                error_type="TimeoutError",
                retryable=True,
                provider_used=provider,
                warnings=warnings,
                latency_ms=latency_ms,
            )
        except requests.HTTPError as exc:
            latency_ms = (time.perf_counter() - started) * 1000
            status = exc.response.status_code if exc.response is not None else None
            retryable = status in (429, 500, 502, 503, 504)
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=f"Search API HTTP error ({status}) from {provider}: {exc}",
                error_type="HTTPError",
                retryable=retryable,
                provider_used=provider,
                warnings=warnings,
                latency_ms=latency_ms,
            )
        except requests.RequestException as exc:
            latency_ms = (time.perf_counter() - started) * 1000
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=f"Network error contacting {provider}: {exc}",
                error_type="NetworkError",
                retryable=True,
                provider_used=provider,
                warnings=warnings,
                latency_ms=latency_ms,
            )

        for item in results:
            context.collected_results.append({"query": query, **item})

        latency_ms = (time.perf_counter() - started) * 1000
        return ToolResult(
            tool_name=self.name,
            success=True,
            data={
                "query": query,
                "provider": provider,
                "result_count": len(results),
                "results": results,
            },
            provider_used=provider,
            warnings=warnings,
            latency_ms=latency_ms,
        )

