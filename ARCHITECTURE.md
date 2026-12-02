# Architecture & Control Flow

`agent-cli` follows a **Plan -> Execute / Recover -> Synthesize -> Report** architecture with strict separation between LLM reasoning (`agent_cli/llm.py`), orchestration (`agent_cli/agent.py`), and deterministic tool execution (`agent_cli/tools/`).

![Architecture Diagram](architecture.svg)

## ASCII Control Flow Diagram

```text
  +-------------------------------------------------------------------+
  | CLI Entrypoint (agent_cli/cli.py)                                 |
  |  - Parses goal, --simulate-failure, --failure-mode, --model       |
  |  - Loads .env & validates credentials (agent_cli/config.py)       |
  +---------------------------------+---------------------------------+
                                    |
                                    v
  +-------------------------------------------------------------------+
  | ResearchAgent (agent_cli/agent.py)                                |
  |                                                                   |
  |  1. PLAN PHASE (LLM reasoning via complete_json)                  |
  |     Goal + ToolRegistry specs ---> ExecutionPlan (2-5 steps)      |
  |     Prints full step-by-step plan BEFORE any tool is called       |
  |                                                                   |
  |  2. EXECUTE & RECOVER LOOP (per PlanStep)                         |
  |     +---> FailureSimulator.intercept_before_call()                |
  |     |        |-- SimulatedTimeoutError (retryable) --+            |
  |     |        v                                       |            |
  |     |     Tool.execute(args, ToolContext)            |            |
  |     |       |- web_search (Tavily -> Serper -> HN fallback)       |
  |     |       |- report_metrics (dedup, stats, JSON artifact)       |
  |     |        |                                       |            |
  |     |        |-- Transient error? --> Exponential backoff retry <-+
  |     |        |-- Retries exhausted / non-retryable?               |
  |     |               v                                             |
  |     |            LLM Recovery Replanner (replan_step)             |
  |     |               |-- retry_modified -> run adapted tool args   |
  |     |               |-- skip_and_continue -> log & proceed        |
  |     |               +-- abort_with_report -> break to synthesis   |
  |                                                                   |
  |  3. SYNTHESIS & REPORT PHASE                                      |
  |     - Ensures report_metrics runs & writes <run_id>_metrics.json  |
  |     - LLM synthesizes Findings strictly from observed results     |
  |     - Renders structured Markdown report & writes _report.md      |
  +-------------------------------------------------------------------+
```

## Mermaid Diagram

```mermaid
flowchart TD
    CLI["CLI (cli.py) + Config (config.py)"] --> Plan["1. LLM Planner (create_plan)"]
    Plan --> PrintPlan["Print Step-by-Step Plan to stdout"]
    PrintPlan --> NextStep{"Next PlanStep?"}

    NextStep -- Yes --> SimCheck{"FailureSimulator<br/>intercept?"}
    SimCheck -- "Timeout injected" --> RetryCheck
    SimCheck -- "Pass through" --> ExecTool["Execute Tool<br/>(web_search / report_metrics)"]

    ExecTool --> ToolOK{"Success?"}
    ToolOK -- Yes --> RecordOK["Record step (succeeded / recovered)"] --> NextStep
    ToolOK -- No --> RetryCheck{"Retryable &<br/>attempts left?"}

    RetryCheck -- Yes --> Backoff["Exponential Backoff Sleep"] --> SimCheck
    RetryCheck -- No --> Replan["LLM Replanner (replan_step)"]

    Replan --> AdaptAction{"Recovery Action"}
    AdaptAction -- "retry_modified" --> ExecAdapted["Execute Adapted Tool Call"] --> RecordAdapt["Record step (adapted / failed)"] --> NextStep
    AdaptAction -- "skip_and_continue" --> RecordSkip["Record step (skipped)"] --> NextStep
    AdaptAction -- "abort_with_report" --> RecordAbort["Record step (failed)"] --> EnsureMetrics

    NextStep -- No --> EnsureMetrics["Ensure report_metrics Executed"]
    EnsureMetrics --> Synth["LLM Synthesis (strictly grounded)"]
    Synth --> Output["Print & Save Markdown Report + JSON Metrics"]
```

## Module Responsibilities

| Module | Responsibility |
| --- | --- |
| `agent_cli/cli.py` | Argument parsing, logging setup, dependency wiring, clean exit codes |
| `agent_cli/config.py` | `.env` loading, LLM provider auto-detection (`openai` / `gemini` / `anthropic`), validation |
| `agent_cli/models.py` | Immutable config and typed trace/result dataclasses (`PlanStep`, `ToolResult`, etc.) |
| `agent_cli/llm.py` | `OpenAICompatibleClient`, `GeminiClient`, `AnthropicClient`, transient retries, 1-shot JSON repair |
| `agent_cli/agent.py` | Plan-before-execute lifecycle, retry/backoff loop, LLM replanning, report rendering |
| `agent_cli/tools/base.py` | `Tool` ABC, `ToolRegistry`, `ToolContext`, `FailureSimulator` |
| `agent_cli/tools/web_search.py` | Tavily/Serper search, missing-key warning + HN Algolia fallback, schema validation |
| `agent_cli/tools/report_metrics.py` | URL deduplication, recency window count, domain breakdown, JSON persistence |
