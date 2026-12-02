"""Base tool abstraction, registry, execution context, and failure injector."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_cli.models import FailureMode, StepExecutionRecord, ToolResult


@dataclass
class ToolContext:
    """Shared execution context passed to tools during an agent run."""

    goal: str
    output_dir: Path
    records: list[StepExecutionRecord] = field(default_factory=list)
    collected_results: list[dict[str, Any]] = field(default_factory=list)
    run_id: str = ""


class Tool(ABC):
    """Abstract base class for all agent-callable tools."""

    name: str
    description: str
    parameters_schema: dict[str, str]

    @abstractmethod
    def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        """Execute the tool with validated arguments and return a normalized ToolResult."""

    def spec_for_prompt(self) -> dict[str, Any]:
        """Return a concise JSON-serializable tool specification for LLM planning."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters_schema,
        }


class ToolRegistry:
    """Registry mapping tool names to concrete Tool implementations."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        """Register a tool instance under its declared name."""
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        """Look up a tool by name, returning None if unknown."""
        return self._tools.get(name)

    def list_specs(self) -> list[dict[str, Any]]:
        """Return tool specifications for all registered tools."""
        return [tool.spec_for_prompt() for tool in self._tools.values()]


class FailureSimulator:
    """Deliberately injects realistic tool failures when --simulate-failure is active."""

    def __init__(self, enabled: bool, mode: FailureMode = "mixed") -> None:
        self.enabled = enabled
        self.mode = mode
        self._search_invocations = 0
        self._injected_timeout = False
        self._corrupt_invocation: int | None = None

    def intercept_before_call(self, tool_name: str, attempt: int) -> ToolResult | None:
        """Optionally return a simulated transient failure before invoking the real tool."""
        if not self.enabled or tool_name != "web_search":
            return None

        if attempt == 1:
            self._search_invocations += 1

        if self.mode in ("timeout", "mixed") and not self._injected_timeout and attempt == 1:
            self._injected_timeout = True
            return ToolResult(
                tool_name=tool_name,
                success=False,
                error="Simulated network timeout after 10.0s while contacting search API.",
                error_type="SimulatedTimeoutError",
                retryable=True,
                warnings=["Failure simulated via --simulate-failure (timeout)."],
            )

        return None

    def corrupt_raw_response_if_needed(self, tool_name: str, attempt: int) -> str | None:
        """Optionally return a malformed raw payload to exercise unexpected-output handling."""
        if not self.enabled or tool_name != "web_search":
            return None

        if self._corrupt_invocation is None:
            if self.mode == "invalid_response" and self._search_invocations == 1:
                self._corrupt_invocation = self._search_invocations
            elif self.mode == "mixed" and self._search_invocations == 2:
                self._corrupt_invocation = self._search_invocations

        if self._corrupt_invocation == self._search_invocations:
            return "{corrupted_json: [missing_closing_bracket, unexpected_schema"

        return None
