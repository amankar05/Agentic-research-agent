"""Command-line entrypoint for the modular research agent."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

from agent_cli.agent import ResearchAgent
from agent_cli.config import DEFAULT_GOAL, ConfigError, build_config
from agent_cli.llm import LLMError, create_llm_client
from agent_cli.tools import FailureSimulator, ReportMetricsTool, ToolRegistry, WebSearchTool


def build_parser() -> argparse.ArgumentParser:
    """Create and configure the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="agent-cli",
        description=(
            "Plan-Execute-Recover CLI agent that decomposes a goal with LLM reasoning, "
            "runs live web search and metrics tools, and outputs a structured Markdown report."
        ),
    )
    parser.add_argument(
        "goal_positional",
        nargs="?",
        default=None,
        help=f"Natural-language goal (defaults to: {DEFAULT_GOAL!r}).",
    )
    parser.add_argument(
        "-g",
        "--goal",
        dest="goal_flag",
        default=None,
        help="Alternative flag to pass the natural-language goal.",
    )
    parser.add_argument(
        "--simulate-failure",
        action="store_true",
        help="Deliberately inject a tool failure (timeout and/or invalid response) to test recovery.",
    )
    parser.add_argument(
        "--failure-mode",
        choices=("mixed", "timeout", "invalid_response"),
        default="mixed",
        help="Failure type to inject when --simulate-failure is set (default: mixed).",
    )
    parser.add_argument(
        "--provider",
        choices=("openai", "gemini", "anthropic"),
        default=None,
        help="Override LLM provider (defaults to auto-detection from env vars).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override LLM model name (e.g., gpt-4o-mini or gemini-2.5-flash).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs"),
        help="Directory where JSON metrics and Markdown reports are saved (default: outputs).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="Maximum automatic retry attempts per failed step (default: 2).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging to stderr.",
    )
    return parser


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.WARNING
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments, wire dependencies, and run the agent."""
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)

    goal = args.goal_flag if args.goal_flag is not None else args.goal_positional

    try:
        config = build_config(
            goal=goal,
            simulate_failure=args.simulate_failure,
            failure_mode=args.failure_mode,
            provider=args.provider,
            model=args.model,
            output_dir=args.output_dir,
            max_retries=args.max_retries,
            verbose=args.verbose,
        )
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    simulator = FailureSimulator(enabled=config.simulate_failure, mode=config.failure_mode)
    registry = ToolRegistry()
    registry.register(
        WebSearchTool(
            tavily_api_key=config.tavily_api_key,
            serper_api_key=config.serper_api_key,
            timeout_seconds=config.request_timeout_seconds,
            failure_simulator=simulator,
        )
    )
    registry.register(ReportMetricsTool())

    try:
        llm_client = create_llm_client(config)
        agent = ResearchAgent(
            config=config,
            llm_client=llm_client,
            registry=registry,
            failure_simulator=simulator,
        )
        agent.run()
    except LLMError as exc:
        print(f"LLM execution error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        return 130

    return 0
