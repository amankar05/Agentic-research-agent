"""Unit tests for WebSearchTool and ReportMetricsTool."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import requests

from agent_cli.models import PlanStep, StepExecutionRecord, ToolResult
from agent_cli.tools.base import ToolContext
from agent_cli.tools.report_metrics import ReportMetricsTool
from agent_cli.tools.web_search import WebSearchTool, validate_and_normalize_results


def _fake_response(status_code: int, text: str) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    if status_code >= 400:
        err = requests.HTTPError(f"HTTP {status_code}", response=resp)
        resp.raise_for_status.side_effect = err
    else:
        resp.raise_for_status.return_value = None
    return resp


class WebSearchAndMetricsToolTests(unittest.TestCase):
    def test_tavily_search_parses_results_and_updates_context(self) -> None:
        session = MagicMock(spec=requests.Session)
        session.post.return_value = _fake_response(
            200,
            json.dumps(
                {
                    "results": [
                        {
                            "title": "Agent SDK v2 Released",
                            "url": "https://www.example.com/agent-sdk",
                            "content": "New deterministic tool-calling guardrails.",
                            "published_date": datetime.now(timezone.utc).isoformat(),
                        }
                    ]
                }
            ),
        )
        tool = WebSearchTool(tavily_api_key="tvly-test", session=session)
        ctx = ToolContext(goal="test", output_dir=Path("outputs"))

        res = tool.execute({"query": "AI agents", "max_results": 3, "days": 7}, ctx)
        self.assertTrue(res.success)
        self.assertEqual(res.provider_used, "tavily")
        self.assertEqual(res.data["result_count"], 1)
        self.assertEqual(len(ctx.collected_results), 1)
        self.assertEqual(ctx.collected_results[0]["domain"], "example.com")

    def test_missing_search_keys_emits_clear_warning_and_uses_public_fallback(self) -> None:
        session = MagicMock(spec=requests.Session)
        session.get.return_value = _fake_response(
            200,
            json.dumps(
                {
                    "hits": [
                        {
                            "objectID": "42",
                            "title": "Open Agent Protocol Draft",
                            "url": "https://news.example.org/oap",
                            "created_at": datetime.now(timezone.utc).isoformat(),
                        }
                    ]
                }
            ),
        )
        tool = WebSearchTool(tavily_api_key=None, serper_api_key=None, session=session)
        ctx = ToolContext(goal="test", output_dir=Path("outputs"))

        res = tool.execute({"query": "AI agents"}, ctx)
        self.assertTrue(res.success)
        self.assertEqual(res.provider_used, "hackernews_fallback")
        self.assertTrue(any("TAVILY_API_KEY" in w for w in res.warnings))
        self.assertEqual(res.data["result_count"], 1)

    def test_malformed_json_raises_structured_invalid_response_error(self) -> None:
        session = MagicMock(spec=requests.Session)
        session.post.return_value = _fake_response(200, "{not-valid-json")
        tool = WebSearchTool(tavily_api_key="tvly-test", session=session)
        ctx = ToolContext(goal="test", output_dir=Path("outputs"))

        res = tool.execute({"query": "AI agents"}, ctx)
        self.assertFalse(res.success)
        self.assertEqual(res.error_type, "InvalidResponseError")
        self.assertTrue(res.retryable)

    def test_validate_rejects_wrong_schema(self) -> None:
        with self.assertRaises(Exception):
            validate_and_normalize_results('{"results": "not-a-list"}', "tavily", 5)

    def test_timeout_returns_retryable_failure(self) -> None:
        session = MagicMock(spec=requests.Session)
        session.post.side_effect = requests.Timeout("read timed out")
        tool = WebSearchTool(tavily_api_key="tvly-test", session=session)
        ctx = ToolContext(goal="test", output_dir=Path("outputs"))

        res = tool.execute({"query": "AI agents"}, ctx)
        self.assertFalse(res.success)
        self.assertEqual(res.error_type, "TimeoutError")
        self.assertTrue(res.retryable)

    def test_report_metrics_computes_dedup_and_saves_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctx = ToolContext(goal="test goal", output_dir=Path(tmp), run_id="run_test")
            now_iso = datetime.now(timezone.utc).isoformat()
            ctx.collected_results = [
                {
                    "query": "q1",
                    "title": "Post A",
                    "url": "https://a.dev/1",
                    "domain": "a.dev",
                    "snippet": "hello",
                    "published_date": now_iso,
                    "provider": "tavily",
                },
                {
                    "query": "q2",
                    "title": "Post A duplicate",
                    "url": "https://a.dev/1",
                    "domain": "a.dev",
                    "snippet": "hello",
                    "published_date": now_iso,
                    "provider": "tavily",
                },
                {
                    "query": "q2",
                    "title": "Post B",
                    "url": "https://b.dev/2",
                    "domain": "b.dev",
                    "snippet": "world!",
                    "published_date": "2020-01-01",
                    "provider": "tavily",
                },
            ]
            step = PlanStep(1, "Search", "web_search", {"query": "q1"}, "rationale", "results")
            ctx.records = [
                StepExecutionRecord(
                    step=step,
                    status="recovered",
                    attempts=2,
                    result=ToolResult(tool_name="web_search", success=True, latency_ms=120.5),
                    errors=["Attempt 1 failed"],
                )
            ]

            tool = ReportMetricsTool()
            res = tool.execute({"recency_days": 7, "save_json": True}, ctx)
            self.assertTrue(res.success)
            metrics = res.data["metrics"]
            self.assertEqual(metrics["research"]["raw_results_collected"], 3)
            self.assertEqual(metrics["research"]["unique_urls"], 2)
            self.assertEqual(metrics["research"]["unique_domains"], 2)
            self.assertEqual(metrics["research"]["recent_results_within_window"], 1)
            self.assertEqual(metrics["execution"]["total_retries"], 1)
            metrics_path = Path(res.data["metrics_file"])
            self.assertTrue(metrics_path.is_file())


if __name__ == "__main__":
    unittest.main()
