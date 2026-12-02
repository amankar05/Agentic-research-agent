# Architecture

![Architecture Diagram](./architecture.svg)

## How a Run Works

1. **CLI & Config (`agent_cli/cli.py`, `agent_cli/config.py`)**
   Parses the goal and flags (`--provider`, `--model`, `--simulate-failure`, `--failure-mode`, `--max-retries`), loads `.env`, and checks that a model API key is available.

2. **Planning (`agent_cli/agent.py`)**
   `ResearchAgent` sends the goal and available tool schemas to `LLMClient.complete_json()` and gets back an `ExecutionPlan` (2 to 5 steps). The full plan is printed to the terminal before any tool runs.

3. **Execution & Recovery (`agent_cli/agent.py`, `agent_cli/tools/`)**
   Each `PlanStep` runs sequentially through `ToolRegistry`:
   - `web_search` queries Tavily or Serper, falling back to the public Hacker News Algolia API if no search key is set.
   - `report_metrics` deduplicates URLs, calculates domain/recency stats, and writes `<run_id>_metrics.json`.
   - When `--simulate-failure` is enabled, `FailureSimulator` injects a timeout, malformed JSON, or missing key error. Transient errors retry with exponential backoff; persistent or schema errors ask the model to pick `retry_modified`, `skip_and_continue`, or `abort_with_report`.

4. **Report Generation (`agent_cli/agent.py`)**
   Once steps finish (or abort), the agent runs `report_metrics` if it hasn't run yet, asks the LLM to summarize only the collected snippets, and writes the final Markdown report to `outputs/`.
