"""Core Plan-Execute-Recover-Synthesize agent orchestrator."""

from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TextIO

from agent_cli.llm import LLMClient, LLMError, complete_json
from agent_cli.models import (
    AgentConfig,
    ExecutionPlan,
    PlanStep,
    RunResult,
    StepExecutionRecord,
    ToolResult,
)
from agent_cli.tools.base import FailureSimulator, ToolContext, ToolRegistry

logger = logging.getLogger(__name__)

PLANNER_SYSTEM_PROMPT = """You are a careful, methodical AI research agent planner.
Given a user goal and the available tools, decompose the goal into a concise, logical sequence of 2 to 5 steps.
Guidelines:
- Always include at least one `web_search` step with focused queries (avoid overly broad single-word queries).
- For goals spanning multiple aspects or asking for "top N" developments, plan 2 focused `web_search` steps covering distinct angles (e.g., major model/framework releases vs. standards/protocols/research), followed by a `report_metrics` step at the end to compute source and reliability metrics.
- Only use tool names that appear in the provided tool list.
- Output strictly valid JSON matching this schema:
{
  "reasoning": "Brief explanation of why this plan fits the goal",
  "steps": [
    {
      "step_id": 1,
      "description": "Human-readable description of what this step does",
      "tool_name": "web_search",
      "tool_args": {"query": "...", "max_results": 5, "days": 7},
      "rationale": "Why this step and tool are needed",
      "expected_output": "What information or artifact this step produces"
    }
  ]
}"""

REPLAN_SYSTEM_PROMPT = """You are an AI agent recovery planner.
A tool step failed even after retries. Inspect the error, the step details, and the prior collected results, then choose the cleanest recovery action.
Allowed actions:
1. "retry_modified": Try a modified tool call (e.g., simplify the search query or set "provider_preference": "public_fallback" if the primary search backend failed or returned corrupted output).
2. "skip_and_continue": Skip this step and continue with remaining steps or synthesize from already-collected results.
3. "abort_with_report": Stop tool execution and synthesize a transparent partial report explaining the failure.

Output strictly valid JSON matching this schema:
{
  "action": "retry_modified" | "skip_and_continue" | "abort_with_report",
  "reason": "Clear explanation of the recovery decision",
  "modified_tool_name": "optional tool name when action is retry_modified",
  "modified_tool_args": {"optional": "args when action is retry_modified"}
}"""

SYNTHESIS_SYSTEM_PROMPT = """You are a rigorous technical analyst writing the Findings section of an agent execution report.
Rules:
- Ground every claim strictly in the observed tool results provided below. NEVER invent URLs, dates, metrics, or developments not present in the tool outputs.
- Cite sources inline using Markdown links `[Title](url)` and include dates when available.
- If the goal asks for top N developments and fewer than N verified developments were found (or search failed), explicitly state the limitation and summarize only what was verified.
- Keep the tone concise, objective, and structured in Markdown."""


class ResearchAgent:
    """Modular Plan-Execute-Recover agent coordinating LLM reasoning and tools."""

    def __init__(
        self,
        *,
        config: AgentConfig,
        llm_client: LLMClient,
        registry: ToolRegistry,
        failure_simulator: FailureSimulator | None = None,
        out: TextIO | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.llm = llm_client
        self.registry = registry
        self.failure_simulator = failure_simulator or FailureSimulator(
            enabled=config.simulate_failure,
            mode=config.failure_mode,
        )
        self.out = out or sys.stdout
        self.sleep_fn = sleep_fn

    def _emit(self, message: str = "") -> None:
        self.out.write(f"{message}\n")
        self.out.flush()

    def create_plan(self, goal: str) -> ExecutionPlan:
        """Use LLM reasoning to decompose the natural-language goal into concrete steps."""
        today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        user_prompt = (
            f"Current UTC date: {today_utc}\n"
            f"Goal: {goal}\n\n"
            f"Available tools:\n{json.dumps(self.registry.list_specs(), indent=2)}\n\n"
            "Produce the step-by-step JSON plan."
        )
        raw_plan = complete_json(
            self.llm,
            system_prompt=PLANNER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            required_keys=("reasoning", "steps"),
        )
        raw_steps = raw_plan.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise LLMError("LLM planner returned an empty or non-list 'steps' field.")

        steps: list[PlanStep] = []
        for idx, item in enumerate(raw_steps, start=1):
            if not isinstance(item, dict):
                continue
            tool_args = item.get("tool_args")
            steps.append(
                PlanStep(
                    step_id=int(item.get("step_id", idx)),
                    description=str(item.get("description") or f"Step {idx}"),
                    tool_name=str(item.get("tool_name") or ""),
                    tool_args=tool_args if isinstance(tool_args, dict) else {},
                    rationale=str(item.get("rationale") or "Supports user goal."),
                    expected_output=str(item.get("expected_output") or "Structured tool output."),
                )
            )

        if not steps:
            raise LLMError("LLM planner produced no valid step objects.")

        return ExecutionPlan(
            goal=goal,
            reasoning=str(raw_plan.get("reasoning") or ""),
            steps=steps,
        )

    def print_plan(self, plan: ExecutionPlan) -> None:
        """Display the step-by-step plan clearly before any tool execution begins."""
        self._emit("=" * 72)
        self._emit("[PLAN] Step-by-step execution plan (generated prior to tool execution)")
        self._emit(f"Goal: {plan.goal}")
        self._emit(f"Planner Reasoning: {plan.reasoning}")
        self._emit("-" * 72)
        for step in plan.steps:
            self._emit(f"  Step {step.step_id}: {step.description}")
            self._emit(f"    Tool:      {step.tool_name}")
            self._emit(f"    Args:      {json.dumps(step.tool_args)}")
            self._emit(f"    Rationale: {step.rationale}")
            self._emit(f"    Expected:  {step.expected_output}")
        self._emit("=" * 72)

    def _invoke_tool_once(
        self,
        tool_name: str,
        tool_args: dict[str, Any],
        attempt: int,
        context: ToolContext,
    ) -> ToolResult:
        tool = self.registry.get(tool_name)
        if tool is None:
            return ToolResult(
                tool_name=tool_name,
                success=False,
                error=f"Unknown tool '{tool_name}' requested by planner.",
                error_type="UnknownToolError",
                retryable=False,
            )

        simulated = self.failure_simulator.intercept_before_call(tool_name, attempt)
        if simulated is not None:
            return simulated

        return tool.execute(tool_args, context)

    def _replan_failed_step(
        self,
        step: PlanStep,
        errors: list[str],
        context: ToolContext,
    ) -> dict[str, Any]:
        """Ask the LLM how to adapt when a step fails persistently."""
        user_prompt = (
            f"Goal: {context.goal}\n"
            f"Failed step {step.step_id}: {step.description}\n"
            f"Original tool: {step.tool_name}\n"
            f"Original args: {json.dumps(step.tool_args)}\n"
            f"Observed errors across attempts:\n{json.dumps(errors, indent=2)}\n"
            f"Results already collected from earlier steps: {len(context.collected_results)}\n"
            f"Available tools:\n{json.dumps(self.registry.list_specs(), indent=2)}\n\n"
            "Choose the best recovery action."
        )
        try:
            return complete_json(
                self.llm,
                system_prompt=REPLAN_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                required_keys=("action", "reason"),
            )
        except LLMError as exc:
            logger.warning("Replanning LLM call failed (%s); falling back to skip_and_continue.", exc)
            return {
                "action": "skip_and_continue",
                "reason": f"Automatic fallback skip after replanner error: {exc}",
            }

    def _execute_step(
        self,
        step: PlanStep,
        context: ToolContext,
    ) -> tuple[StepExecutionRecord, bool]:
        """Execute one step with retry/backoff and LLM-driven adaptation on persistent failure."""
        self._emit(f"\n[EXEC] Step {step.step_id}: {step.description} ({step.tool_name})")
        errors: list[str] = []
        max_attempts = 1 + self.config.max_retries
        last_result: ToolResult | None = None

        for attempt in range(1, max_attempts + 1):
            result = self._invoke_tool_once(step.tool_name, step.tool_args, attempt, context)
            last_result = result

            for warning in result.warnings:
                logger.warning("Step %s warning: %s", step.step_id, warning)
                self._emit(f"  [WARN] {warning}")

            if result.success:
                status = "succeeded" if attempt == 1 else "recovered"
                recovery_note = (
                    f"Succeeded on retry attempt {attempt}/{max_attempts} after transient failure."
                    if attempt > 1
                    else None
                )
                count_info = (
                    f" ({result.data.get('result_count')} results via {result.provider_used})"
                    if "result_count" in result.data
                    else ""
                )
                self._emit(f"  [OK] Step {step.step_id} {status}{count_info} [{result.latency_ms:.1f}ms]")
                return (
                    StepExecutionRecord(
                        step=step,
                        status=status,
                        attempts=attempt,
                        result=result,
                        errors=errors,
                        recovery_action=recovery_note,
                    ),
                    False,
                )

            err_msg = f"Attempt {attempt}/{max_attempts} [{result.error_type}]: {result.error}"
            errors.append(err_msg)
            logger.error("Step %s failed: %s", step.step_id, err_msg)
            self._emit(f"  [FAIL] {err_msg}")

            if not result.retryable or attempt == max_attempts:
                break

            delay = self.config.retry_backoff_seconds * (2 ** (attempt - 1))
            self._emit(f"  [RETRY] Waiting {delay:.2f}s before retry attempt {attempt + 1}...")
            self.sleep_fn(delay)

        # Retries exhausted or non-retryable error -> LLM plan adaptation
        self._emit(f"  [ADAPT] Consulting LLM recovery planner for Step {step.step_id}...")
        decision = self._replan_failed_step(step, errors, context)
        action = str(decision.get("action") or "skip_and_continue")
        reason = str(decision.get("reason") or "No reason provided.")
        self._emit(f"  [PLAN ADAPTED] Action={action} | Reason: {reason}")

        if action == "retry_modified":
            mod_tool = str(decision.get("modified_tool_name") or step.tool_name)
            mod_args = decision.get("modified_tool_args")
            if not isinstance(mod_args, dict):
                mod_args = step.tool_args
            self._emit(f"  [EXEC ADAPTED] {mod_tool} args={json.dumps(mod_args)}")
            adapted_result = self._invoke_tool_once(mod_tool, mod_args, 1, context)
            for warning in adapted_result.warnings:
                logger.warning("Adapted step %s warning: %s", step.step_id, warning)
                self._emit(f"  [WARN] {warning}")

            if adapted_result.success:
                self._emit(
                    f"  [OK] Adapted Step {step.step_id} succeeded [{adapted_result.latency_ms:.1f}ms]"
                )
                return (
                    StepExecutionRecord(
                        step=step,
                        status="adapted",
                        attempts=len(errors) + 1,
                        result=adapted_result,
                        errors=errors,
                        recovery_action=f"Adapted via retry_modified ({mod_tool}): {reason}",
                    ),
                    False,
                )

            adapted_err = (
                f"Adapted attempt [{adapted_result.error_type}]: {adapted_result.error}"
            )
            errors.append(adapted_err)
            self._emit(f"  [FAIL] {adapted_err}")
            return (
                StepExecutionRecord(
                    step=step,
                    status="failed",
                    attempts=len(errors),
                    result=adapted_result,
                    errors=errors,
                    recovery_action=f"Attempted adaptation ({mod_tool}) but failed: {reason}",
                ),
                False,
            )

        if action == "abort_with_report":
            return (
                StepExecutionRecord(
                    step=step,
                    status="failed",
                    attempts=len(errors),
                    result=last_result,
                    errors=errors,
                    recovery_action=f"Aborted remaining steps cleanly: {reason}",
                ),
                True,
            )

        return (
            StepExecutionRecord(
                step=step,
                status="skipped",
                attempts=len(errors),
                result=last_result,
                errors=errors,
                recovery_action=f"Skipped step and continued: {reason}",
            ),
            False,
        )

    def _synthesize_findings(
        self,
        plan: ExecutionPlan,
        context: ToolContext,
        metrics: dict[str, Any],
    ) -> str:
        """Use LLM reasoning to synthesize grounded findings from observed tool outputs."""
        trace_summary = [
            {
                "step_id": rec.step.step_id,
                "description": rec.step.description,
                "tool": rec.step.tool_name,
                "status": rec.status,
                "attempts": rec.attempts,
                "errors": rec.errors,
                "recovery_action": rec.recovery_action,
            }
            for rec in context.records
        ]
        user_prompt = (
            f"Goal: {plan.goal}\n\n"
            f"Execution Trace:\n{json.dumps(trace_summary, indent=2)}\n\n"
            f"Computed Metrics:\n{json.dumps(metrics.get('research', {}), indent=2)}\n\n"
            f"Collected Search Results ({len(context.collected_results)} total):\n"
            f"{json.dumps(context.collected_results, indent=2)}\n\n"
            "Write a clear, structured Markdown Findings section answering the goal based strictly "
            "on the collected search results above."
        )
        return self.llm.complete(
            system_prompt=SYNTHESIS_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            json_mode=False,
        ).strip()

    def _render_markdown_report(
        self,
        *,
        plan: ExecutionPlan,
        records: list[StepExecutionRecord],
        metrics: dict[str, Any],
        findings_markdown: str,
        duration_seconds: float,
        metrics_file: str | None,
        report_file: str,
    ) -> str:
        """Assemble the final structured Markdown report."""
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        sim_label = (
            f"enabled (mode={self.config.failure_mode})"
            if self.config.simulate_failure
            else "disabled"
        )

        lines: list[str] = [
            "# Agent Execution Report",
            "",
            "## 1. Goal & Run Metadata",
            f"- **Goal:** {plan.goal}",
            f"- **Run ID:** `{metrics.get('run_id', 'n/a')}`",
            f"- **Generated:** {now_str}",
            f"- **LLM:** `{self.config.llm_provider}:{self.config.llm_model}`",
            f"- **Failure Simulation:** `{sim_label}`",
            f"- **Total Duration:** {duration_seconds:.2f}s",
            "",
            "## 2. Execution Plan & Rationale",
            f"**Planner Reasoning:** {plan.reasoning}",
            "",
            "| Step | Tool | Purpose / Rationale | Expected Output |",
            "| --- | --- | --- | --- |",
        ]
        for step in plan.steps:
            rationale = step.rationale.replace("|", "\\|")
            desc = step.description.replace("|", "\\|")
            expected = step.expected_output.replace("|", "\\|")
            lines.append(f"| {step.step_id}. {desc} | `{step.tool_name}` | {rationale} | {expected} |")

        lines.extend(
            [
                "",
                "## 3. Execution Trace, Failures & Recovery",
                "| Step | Tool | Status | Attempts | Recovery / Notes |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        any_failures = False
        any_warnings = False
        for rec in records:
            if rec.errors:
                any_failures = True
            if rec.result and rec.result.warnings:
                any_warnings = True
            notes = rec.recovery_action or (
                f"Completed normally ({rec.result.provider_used})"
                if rec.result and rec.result.provider_used
                else "Completed normally"
            )
            notes = notes.replace("|", "\\|")
            lines.append(
                f"| {rec.step.step_id} | `{rec.step.tool_name}` | **{rec.status}** | {rec.attempts} | {notes} |"
            )

        if any_failures or any_warnings:
            lines.extend(["", "### Logged Failures & Warnings"])
            for rec in records:
                for err in rec.errors:
                    lines.append(f"- **Step {rec.step.step_id} (`{rec.step.tool_name}`):** {err}")
                if rec.result:
                    for warn in rec.result.warnings:
                        lines.append(f"- **Step {rec.step.step_id} warning:** {warn}")
        else:
            lines.extend(["", "- No tool failures or warnings occurred during this run."])

        res_metrics = metrics.get("research", {})
        total_attempts = sum(rec.attempts for rec in records)
        total_retries = sum(max(0, rec.attempts - 1) for rec in records)
        total_errors = sum(len(rec.errors) for rec in records)
        total_latency_ms = round(
            sum(rec.result.latency_ms for rec in records if rec.result is not None),
            2,
        )
        lines.extend(
            [
                "",
                "## 4. Findings",
                findings_markdown,
                "",
                "## 5. Metrics & Artifacts",
                f"- **Steps Executed:** {len(records)}",
                f"- **Total Attempts / Retries:** {total_attempts} / {total_retries}",
                f"- **Total Errors Logged:** {total_errors}",
                f"- **Total Tool Latency:** {total_latency_ms} ms",
                f"- **Raw Search Results:** {res_metrics.get('raw_results_collected', 0)}",
                f"- **Unique URLs / Domains:** {res_metrics.get('unique_urls', 0)} / {res_metrics.get('unique_domains', 0)}",
                f"- **Dated Results Within {res_metrics.get('recency_window_days', 7)}d Window:** {res_metrics.get('recent_results_within_window', 0)}",
                f"- **Domain Breakdown:** `{json.dumps(res_metrics.get('domain_breakdown', {}))}`",
                f"- **Report Artifact:** `{report_file}`",
            ]
        )
        if metrics_file:
            lines.append(f"- **Metrics Artifact:** `{metrics_file}`")

        return "\n".join(lines) + "\n"

    def run(self) -> RunResult:
        """Execute the full Plan -> Execute/Recover -> Synthesize -> Report lifecycle."""
        run_started = time.perf_counter()
        run_id = datetime.now(timezone.utc).strftime("run_%Y%m%d_%H%M%S")
        context = ToolContext(
            goal=self.config.goal,
            output_dir=self.config.output_dir,
            run_id=run_id,
        )

        self._emit(f"[INIT] Goal: {self.config.goal}")
        self._emit(
            f"[INIT] LLM: {self.config.llm_provider}:{self.config.llm_model} | "
            f"simulate_failure={self.config.simulate_failure} ({self.config.failure_mode})"
        )

        # 1. Plan BEFORE executing any tools
        plan = self.create_plan(self.config.goal)
        self.print_plan(plan)

        # 2. Execute steps with retry & LLM recovery
        metrics_data: dict[str, Any] = {}
        metrics_file: str | None = None
        for step in plan.steps:
            record, should_abort = self._execute_step(step, context)
            context.records.append(record)
            if (
                step.tool_name == "report_metrics"
                and record.result is not None
                and record.result.success
            ):
                metrics_data = record.result.data.get("metrics", {})
                metrics_file = record.result.data.get("metrics_file")
            if should_abort:
                self._emit("[ABORT] Stopping further tool calls; generating transparent partial report.")
                break

        # Ensure report_metrics runs even if the LLM plan skipped/omitted it
        if not metrics_data:
            metrics_tool = self.registry.get("report_metrics")
            if metrics_tool is not None:
                fallback_step = PlanStep(
                    step_id=len(plan.steps) + 1,
                    description="Compute summary metrics and persist JSON artifact",
                    tool_name="report_metrics",
                    tool_args={"recency_days": 7, "save_json": True},
                    rationale="Ensure every run emits deterministic metrics.",
                    expected_output="Structured JSON metrics summary.",
                )
                self._emit("\n[EXEC] Auto-running report_metrics helper for final summary...")
                res = metrics_tool.execute(fallback_step.tool_args, context)
                context.records.append(
                    StepExecutionRecord(
                        step=fallback_step,
                        status="succeeded" if res.success else "failed",
                        attempts=1,
                        result=res,
                        recovery_action="Auto-invoked post-execution metrics summary.",
                    )
                )
                if res.success:
                    metrics_data = res.data.get("metrics", {})
                    metrics_file = res.data.get("metrics_file")

        # 3. Synthesize findings with LLM reasoning
        self._emit("\n[SYNTHESIS] Generating final structured Markdown report...")
        findings_md = self._synthesize_findings(plan, context, metrics_data)
        duration = time.perf_counter() - run_started

        out_dir = Path(self.config.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        report_path = out_dir / f"{run_id}_report.md"

        full_report = self._render_markdown_report(
            plan=plan,
            records=context.records,
            metrics=metrics_data,
            findings_markdown=findings_md,
            duration_seconds=duration,
            metrics_file=metrics_file,
            report_file=str(report_path),
        )
        report_path.write_text(full_report, encoding="utf-8")

        saved_files = [str(report_path)]
        if metrics_file:
            saved_files.append(metrics_file)

        self._emit("\n" + full_report)
        return RunResult(
            goal=self.config.goal,
            plan=plan,
            records=context.records,
            metrics=metrics_data,
            findings_markdown=findings_md,
            full_report_markdown=full_report,
            saved_files=saved_files,
            duration_seconds=duration,
        )
