"""End-to-end tests for ResearchAgent planning, execution, failure recovery, and reporting."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import requests

from agent_cli.agent import ResearchAgent
from agent_cli.llm import LLMClient
from agent_cli.models import AgentConfig
from agent_cli.tools.base import FailureSimulator, ToolRegistry
from agent_cli.tools.report_metrics import ReportMetricsTool
from agent_cli.tools.web_search import WebSearchTool


class ScriptedLLM(LLMClient):
    """Deterministic LLM double returning scripted JSON/text responses in order."""

    def __init__(self, outputs: list[str]) -> None:
        self._outputs = list(outputs)

    def complete(self, *, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        return self._outputs.pop(0)


def _mock_tavily_session() -> MagicMock:
    session = MagicMock(spec=requests.Session)
    now_iso = datetime.now(timezone.utc).isoformat()

    def fake_post(url: str, json: dict, timeout: float) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        query = json.get("query", "")
        resp.text = (
            '{"results": ['
            f'{{"title": "Update for {query}", "url": "https://example.com/{abs(hash(query)) % 1000}", '
            f'"content": "Verified update about {query}.", "published_date": "{now_iso}"}}'
            "]}"
        )
        return resp

    session.post.side_effect = fake_post
    return session


class ResearchAgentTests(unittest.TestCase):
    def _make_plan_json(self) -> str:
        return json.dumps(
            {
                "reasoning": "Search two complementary angles then compute metrics.",
                "steps": [
                    {
                        "step_id": 1,
                        "description": "Search recent AI agent framework releases",
                        "tool_name": "web_search",
                        "tool_args": {"query": "AI agent frameworks release last week", "max_results": 3, "days": 7},
                        "rationale": "Capture SDK and framework updates.",
                        "expected_output": "List of recent framework articles.",
                    },
                    {
                        "step_id": 2,
                        "description": "Search recent agent protocol and benchmark news",
                        "tool_name": "web_search",
                        "tool_args": {"query": "AI agents MCP benchmark news", "max_results": 3, "days": 7},
                        "rationale": "Capture interoperability and evaluation updates.",
                        "expected_output": "List of recent protocol/benchmark articles.",
                    },
                    {
                        "step_id": 3,
                        "description": "Compute execution and source diversity metrics",
                        "tool_name": "report_metrics",
                        "tool_args": {"recency_days": 7, "save_json": True},
                        "rationale": "Verify source counts and persist structured JSON metrics.",
                        "expected_output": "Metrics JSON artifact.",
                    },
                ],
            }
        )

    def test_normal_run_prints_plan_before_tools_and_saves_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AgentConfig(
                goal="Test goal",
                llm_provider="openai",
                llm_model="gpt-4o-mini",
                llm_api_key="test-key",
                tavily_api_key="tvly-test",
                simulate_failure=False,
                output_dir=Path(tmp),
            )
            llm = ScriptedLLM(
                [
                    self._make_plan_json(),
                    "### Top Verified Developments\n1. Verified update from search results.",
                ]
            )
            simulator = FailureSimulator(enabled=False)
            registry = ToolRegistry()
            registry.register(
                WebSearchTool(
                    tavily_api_key="tvly-test",
                    session=_mock_tavily_session(),
                    failure_simulator=simulator,
                )
            )
            registry.register(ReportMetricsTool())

            buf = io.StringIO()
            agent = ResearchAgent(
                config=cfg,
                llm_client=llm,
                registry=registry,
                failure_simulator=simulator,
                out=buf,
                sleep_fn=lambda _: None,
            )
            result = agent.run()

            output_text = buf.getvalue()
            plan_idx = output_text.index("[PLAN]")
            exec_idx = output_text.index("[EXEC]")
            self.assertLess(plan_idx, exec_idx)
            self.assertEqual([r.status for r in result.records], ["succeeded", "succeeded", "succeeded"])
            self.assertEqual(len(result.saved_files), 2)
            for path_str in result.saved_files:
                self.assertTrue(Path(path_str).is_file())

    def test_simulate_failure_mixed_recovers_timeout_and_adapts_invalid_response(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AgentConfig(
                goal="Test failure recovery",
                llm_provider="openai",
                llm_model="gpt-4o-mini",
                llm_api_key="test-key",
                tavily_api_key="tvly-test",
                simulate_failure=True,
                failure_mode="mixed",
                max_retries=2,
                output_dir=Path(tmp),
            )
            replan_json = json.dumps(
                {
                    "action": "retry_modified",
                    "reason": "Primary response was corrupted; retry with simplified query.",
                    "modified_tool_name": "web_search",
                    "modified_tool_args": {"query": "AI agents news", "max_results": 3, "days": 7},
                }
            )
            llm = ScriptedLLM(
                [
                    self._make_plan_json(),
                    replan_json,
                    "### Findings\nRecovered after timeout and adapted after corrupted payload.",
                ]
            )
            simulator = FailureSimulator(enabled=True, mode="mixed")
            registry = ToolRegistry()
            registry.register(
                WebSearchTool(
                    tavily_api_key="tvly-test",
                    session=_mock_tavily_session(),
                    failure_simulator=simulator,
                )
            )
            registry.register(ReportMetricsTool())

            buf = io.StringIO()
            agent = ResearchAgent(
                config=cfg,
                llm_client=llm,
                registry=registry,
                failure_simulator=simulator,
                out=buf,
                sleep_fn=lambda _: None,
            )
            result = agent.run()

            statuses = [r.status for r in result.records]
            self.assertEqual(statuses, ["recovered", "adapted", "succeeded"])
            self.assertIn("SimulatedTimeoutError", result.full_report_markdown)
            self.assertIn("InvalidResponseError", result.full_report_markdown)
            self.assertIn("[PLAN ADAPTED]", buf.getvalue())

    def test_unknown_tool_triggers_clean_replan_instead_of_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_plan = json.dumps(
                {
                    "reasoning": "Use nonexistent tool then finish.",
                    "steps": [
                        {
                            "step_id": 1,
                            "description": "Call unknown tool",
                            "tool_name": "nonexistent_tool",
                            "tool_args": {},
                            "rationale": "Test error handling.",
                            "expected_output": "Nothing.",
                        }
                    ],
                }
            )
            replan_json = json.dumps(
                {
                    "action": "skip_and_continue",
                    "reason": "Unknown tool is unavailable; skip and report.",
                }
            )
            cfg = AgentConfig(
                goal="Test unknown tool",
                llm_provider="openai",
                llm_model="gpt-4o-mini",
                llm_api_key="test-key",
                output_dir=Path(tmp),
            )
            llm = ScriptedLLM([bad_plan, replan_json, "No verified search results collected."])
            registry = ToolRegistry()
            registry.register(ReportMetricsTool())

            buf = io.StringIO()
            agent = ResearchAgent(
                config=cfg,
                llm_client=llm,
                registry=registry,
                out=buf,
                sleep_fn=lambda _: None,
            )
            result = agent.run()
            self.assertEqual(result.records[0].status, "skipped")
            self.assertEqual(result.records[1].tool_name if hasattr(result.records[1], "tool_name") else result.records[1].step.tool_name, "report_metrics")
            self.assertIn("UnknownToolError", result.full_report_markdown)


if __name__ == "__main__":
    unittest.main()
