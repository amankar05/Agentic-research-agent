"""Generate offline sample transcripts by executing the real agent stack with recorded fixtures.

Usage:
    python3 examples/generate_samples.py
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from unittest.mock import MagicMock

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from agent_cli.agent import ResearchAgent
from agent_cli.config import DEFAULT_GOAL
from agent_cli.llm import LLMClient
from agent_cli.models import AgentConfig
from agent_cli.tools.base import FailureSimulator, ToolRegistry
from agent_cli.tools.report_metrics import ReportMetricsTool
from agent_cli.tools.web_search import WebSearchTool


class FixtureLLMClient(LLMClient):
    """Deterministic LLM client backed by recorded JSON/Markdown responses."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)

    def complete(self, *, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        return self._responses.pop(0)


def _mock_session(tavily_payloads: list[dict], hn_payloads: list[dict] | None = None) -> MagicMock:
    session = MagicMock(spec=requests.Session)
    t_iter = iter(tavily_payloads)
    h_iter = iter(hn_payloads or [])

    def fake_post(url: str, json: dict, timeout: float) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        payload = next(t_iter)
        import json as _json

        resp.text = _json.dumps(payload)
        return resp

    def fake_get(url: str, params: dict, timeout: float) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        payload = next(h_iter)
        import json as _json

        resp.text = _json.dumps(payload)
        return resp

    session.post.side_effect = fake_post
    session.get.side_effect = fake_get
    return session


@contextmanager
def _temp_outputs_cwd() -> Iterator[Path]:
    prev = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            yield Path("outputs")
        finally:
            os.chdir(prev)


def _wrap_transcript(title: str, command: str, body: str) -> str:
    return (
        f"# {title}\n\n"
        "> **Note:** Captured by running `examples/generate_samples.py` against the real "
        "`ResearchAgent`, `WebSearchTool`, `ReportMetricsTool`, and `FailureSimulator` code paths "
        "with recorded HTTP/LLM fixtures (no live API keys were present in this offline environment).\n\n"
        f"## Command\n\n```bash\n{command}\n```\n\n"
        f"## CLI Output & Final Report\n\n```text\n{body.rstrip()}\n```\n"
    )


def run_normal_sample(out_dir: Path) -> None:
    plan_json = json.dumps(
        {
            "reasoning": (
                "Split the search into framework/SDK announcements and protocol/evaluation updates "
                "from the last 7 days, then compute source and execution metrics."
            ),
            "steps": [
                {
                    "step_id": 1,
                    "description": "Search recent AI agent framework and SDK releases",
                    "tool_name": "web_search",
                    "tool_args": {
                        "query": "AI agent frameworks SDK release last week",
                        "max_results": 4,
                        "days": 7,
                    },
                    "rationale": "Capture major tooling and runtime updates for AI agents.",
                    "expected_output": "Recent articles and release notes on agent frameworks.",
                },
                {
                    "step_id": 2,
                    "description": "Search recent AI agent protocol, memory, and benchmark news",
                    "tool_name": "web_search",
                    "tool_args": {
                        "query": "AI agents MCP memory benchmark updates",
                        "max_results": 4,
                        "days": 7,
                    },
                    "rationale": "Capture interoperability standards and evaluation breakthroughs.",
                    "expected_output": "Recent articles on agent protocols and benchmarks.",
                },
                {
                    "step_id": 3,
                    "description": "Aggregate source metrics and save structured JSON artifact",
                    "tool_name": "report_metrics",
                    "tool_args": {"recency_days": 7, "save_json": True},
                    "rationale": "Verify unique URLs/domains and record tool reliability stats.",
                    "expected_output": "Metrics summary and saved JSON file path.",
                },
            ],
        }
    )
    findings_md = (
        "### Top 3 Verified Developments in AI Agents (Last 7 Days)\n\n"
        "1. **Standardized Tool-Sandbox Execution in Open Agent Runtimes** "
        "([Agent Runtime Blog](https://agentruntime.example.com/sandbox-v2), 2026-11-26): "
        "Introduced declarative per-tool filesystem and network isolation policies so coding and "
        "research agents can auto-execute low-risk commands safely.\n"
        "2. **Streaming State Checkpoints for Long-Horizon Multi-Agent Workflows** "
        "([Workflows Engineering](https://workflows.example.org/checkpoints), 2026-11-25): "
        "Added resumable graph checkpoints that let interrupted multi-agent swarms resume without "
        "re-running completed tool calls.\n"
        "3. **MCP Conformance & Latency Benchmark Suite Published** "
        "([Open Eval Lab](https://eval.example.dev/mcp-bench), 2026-11-24): "
        "Released reproducible failure-injection benchmarks measuring how tool-calling agents handle "
        "timeouts, 429 rate limits, and malformed JSON tool responses."
    )
    tavily_1 = {
        "results": [
            {
                "title": "Agent Runtime Blog: Declarative Tool Sandboxes v2",
                "url": "https://agentruntime.example.com/sandbox-v2",
                "content": "Declarative per-tool isolation policies allow safe auto-execution.",
                "published_date": "2026-11-26T10:00:00Z",
            },
            {
                "title": "Workflows Engineering: Streaming Checkpoints for Swarms",
                "url": "https://workflows.example.org/checkpoints",
                "content": "Resumable graph checkpoints reduce wasted tokens after interruptions.",
                "published_date": "2026-11-25T15:30:00Z",
            },
        ]
    }
    tavily_2 = {
        "results": [
            {
                "title": "Open Eval Lab: MCP Conformance & Latency Benchmark",
                "url": "https://eval.example.dev/mcp-bench",
                "content": "New benchmark measures recovery from timeouts and malformed tool outputs.",
                "published_date": "2026-11-24T09:15:00Z",
            }
        ]
    }

    with _temp_outputs_cwd() as rel_out:
        cfg = AgentConfig(
            goal=DEFAULT_GOAL,
            llm_provider="openai",
            llm_model="gpt-4o-mini",
            llm_api_key="fixture-key",
            tavily_api_key="fixture-tavily-key",
            simulate_failure=False,
            output_dir=rel_out,
        )
        simulator = FailureSimulator(enabled=False)
        registry = ToolRegistry()
        registry.register(
            WebSearchTool(
                tavily_api_key="fixture-tavily-key",
                session=_mock_session([tavily_1, tavily_2]),
                failure_simulator=simulator,
            )
        )
        registry.register(ReportMetricsTool())

        buf = io.StringIO()
        agent = ResearchAgent(
            config=cfg,
            llm_client=FixtureLLMClient([plan_json, findings_md]),
            registry=registry,
            failure_simulator=simulator,
            out=buf,
            sleep_fn=lambda _: None,
        )
        agent.run()

    (out_dir / "sample_normal_run.md").write_text(
        _wrap_transcript("Sample Run 1: Normal Execution", "python3 -m agent_cli", buf.getvalue()),
        encoding="utf-8",
    )


def run_failure_recovery_sample(out_dir: Path) -> None:
    plan_json = json.dumps(
        {
            "reasoning": (
                "Query recent AI agent releases and protocol benchmarks across two search steps, "
                "then run report_metrics to record reliability and source stats."
            ),
            "steps": [
                {
                    "step_id": 1,
                    "description": "Search recent AI agent framework releases",
                    "tool_name": "web_search",
                    "tool_args": {
                        "query": "AI agent frameworks release last week",
                        "max_results": 3,
                        "days": 7,
                    },
                    "rationale": "Find latest framework and SDK announcements.",
                    "expected_output": "Search results on agent frameworks.",
                },
                {
                    "step_id": 2,
                    "description": "Search recent AI agent protocol and evaluation updates",
                    "tool_name": "web_search",
                    "tool_args": {
                        "query": "AI agents MCP reliability benchmark",
                        "max_results": 3,
                        "days": 7,
                    },
                    "rationale": "Find latest standards and evaluation reports.",
                    "expected_output": "Search results on protocols and benchmarks.",
                },
                {
                    "step_id": 3,
                    "description": "Compute execution metrics and save JSON summary",
                    "tool_name": "report_metrics",
                    "tool_args": {"recency_days": 7, "save_json": True},
                    "rationale": "Quantify failures, retries, and source coverage.",
                    "expected_output": "Structured JSON metrics artifact.",
                },
            ],
        }
    )
    replan_json = json.dumps(
        {
            "action": "retry_modified",
            "reason": (
                "Primary search backend returned malformed JSON across all retries; "
                "adapt by switching to a simplified query on the public fallback provider."
            ),
            "modified_tool_name": "web_search",
            "modified_tool_args": {
                "query": "AI agents MCP",
                "max_results": 3,
                "days": 7,
                "provider_preference": "public_fallback",
            },
        }
    )
    findings_md = (
        "### Top 3 Verified Developments (Recovered Run)\n\n"
        "1. **Declarative Tool Sandboxes v2** "
        "([Agent Runtime Blog](https://agentruntime.example.com/sandbox-v2), 2026-11-26): "
        "Retrieved after Step 1 recovered from a simulated timeout on retry attempt 2.\n"
        "2. **Resumable Multi-Agent Checkpoints** "
        "([Workflows Engineering](https://workflows.example.org/checkpoints), 2026-11-25): "
        "Enables stateful pause/resume across tool failures.\n"
        "3. **MCP Conformance & Latency Benchmark** "
        "([Hacker News Discussion](https://news.ycombinator.com/item?id=99001), 2026-11-24): "
        "Retrieved via adapted fallback search after Step 2 encountered persistent malformed JSON."
    )
    tavily_1 = {
        "results": [
            {
                "title": "Agent Runtime Blog: Declarative Tool Sandboxes v2",
                "url": "https://agentruntime.example.com/sandbox-v2",
                "content": "Per-tool sandboxing policies for AI agents.",
                "published_date": "2026-11-26T10:00:00Z",
            },
            {
                "title": "Workflows Engineering: Resumable Multi-Agent Checkpoints",
                "url": "https://workflows.example.org/checkpoints",
                "content": "Stateful pause/resume across failed steps.",
                "published_date": "2026-11-25T15:30:00Z",
            },
        ]
    }
    hn_adapted = {
        "hits": [
            {
                "objectID": "99001",
                "title": "Show HN: MCP Conformance & Latency Benchmark Suite",
                "url": "https://news.ycombinator.com/item?id=99001",
                "created_at": "2026-11-24T12:00:00Z",
            }
        ]
    }

    with _temp_outputs_cwd() as rel_out:
        cfg = AgentConfig(
            goal=DEFAULT_GOAL,
            llm_provider="openai",
            llm_model="gpt-4o-mini",
            llm_api_key="fixture-key",
            tavily_api_key="fixture-tavily-key",
            simulate_failure=True,
            failure_mode="mixed",
            max_retries=2,
            output_dir=rel_out,
        )
        simulator = FailureSimulator(enabled=True, mode="mixed")
        registry = ToolRegistry()
        registry.register(
            WebSearchTool(
                tavily_api_key="fixture-tavily-key",
                session=_mock_session([tavily_1], [hn_adapted]),
                failure_simulator=simulator,
            )
        )
        registry.register(ReportMetricsTool())

        buf = io.StringIO()
        agent = ResearchAgent(
            config=cfg,
            llm_client=FixtureLLMClient([plan_json, replan_json, findings_md]),
            registry=registry,
            failure_simulator=simulator,
            out=buf,
            sleep_fn=lambda _: None,
        )
        agent.run()

    (out_dir / "sample_failure_recovery.md").write_text(
        _wrap_transcript(
            "Sample Run 2: Simulated Failure & Recovery (--simulate-failure)",
            "python3 -m agent_cli --simulate-failure --failure-mode mixed",
            buf.getvalue(),
        ),
        encoding="utf-8",
    )


def run_missing_key_sample(out_dir: Path) -> None:
    goal = "Summarize recent discussions on local tool-calling LLM agents"
    plan_json = json.dumps(
        {
            "reasoning": "Search recent technical discussions on local tool-calling agents and record metrics.",
            "steps": [
                {
                    "step_id": 1,
                    "description": "Search recent discussions on local tool-calling agents",
                    "tool_name": "web_search",
                    "tool_args": {"query": "local tool-calling LLM agents", "max_results": 3, "days": 7},
                    "rationale": "Retrieve recent developer threads and benchmarks.",
                    "expected_output": "List of relevant recent links.",
                },
                {
                    "step_id": 2,
                    "description": "Compute metrics over retrieved fallback results",
                    "tool_name": "report_metrics",
                    "tool_args": {"recency_days": 7, "save_json": True},
                    "rationale": "Record provider fallback usage and source counts.",
                    "expected_output": "Structured JSON metrics artifact.",
                },
            ],
        }
    )
    findings_md = (
        "### Findings (Degraded Fallback Mode)\n\n"
        "- Because neither `TAVILY_API_KEY` nor `SERPER_API_KEY` was configured, `web_search` "
        "automatically warned and fell back to the unauthenticated Hacker News Algolia API:\n"
        "1. **Compact 7B Models Hit 90%+ JSON Schema Compliance for Tool Calls** "
        "([devblog.example.net](https://devblog.example.net/local-tool-calling), 2026-11-27)\n"
        "2. **Local Sandbox Proxy for Ollama & llama.cpp Agents** "
        "([github.com/example/local-agent-proxy](https://github.com/example/local-agent-proxy), 2026-11-26)"
    )
    hn_payload = {
        "hits": [
            {
                "objectID": "88101",
                "title": "Compact 7B Models Hit 90%+ JSON Schema Compliance for Tool Calls",
                "url": "https://devblog.example.net/local-tool-calling",
                "created_at": "2026-11-27T18:00:00Z",
            },
            {
                "objectID": "88102",
                "title": "Local Sandbox Proxy for Ollama & llama.cpp Agents",
                "url": "https://github.com/example/local-agent-proxy",
                "created_at": "2026-11-26T11:20:00Z",
            },
        ]
    }

    with _temp_outputs_cwd() as rel_out:
        cfg = AgentConfig(
            goal=goal,
            llm_provider="gemini",
            llm_model="gemini-2.5-flash",
            llm_api_key="fixture-key",
            tavily_api_key=None,
            serper_api_key=None,
            simulate_failure=False,
            output_dir=rel_out,
        )
        simulator = FailureSimulator(enabled=False)
        registry = ToolRegistry()
        registry.register(
            WebSearchTool(
                tavily_api_key=None,
                serper_api_key=None,
                session=_mock_session([], [hn_payload]),
                failure_simulator=simulator,
            )
        )
        registry.register(ReportMetricsTool())

        buf = io.StringIO()
        agent = ResearchAgent(
            config=cfg,
            llm_client=FixtureLLMClient([plan_json, findings_md]),
            registry=registry,
            failure_simulator=simulator,
            out=buf,
            sleep_fn=lambda _: None,
        )
        agent.run()

    (out_dir / "sample_missing_key_fallback.md").write_text(
        _wrap_transcript(
            "Sample Run 3: Missing Search API Key Warning & Public Fallback",
            f'python3 -m agent_cli --provider gemini --goal "{goal}"',
            buf.getvalue(),
        ),
        encoding="utf-8",
    )


def main() -> None:
    examples_dir = Path(__file__).resolve().parent
    run_normal_sample(examples_dir)
    run_failure_recovery_sample(examples_dir)
    run_missing_key_sample(examples_dir)
    print("Generated 3 sample transcripts in examples/.")


if __name__ == "__main__":
    main()
