# Sample Run 2: Simulated Failure & Recovery (--simulate-failure)

> **Note:** Captured by running `examples/generate_samples.py` against the real `ResearchAgent`, `WebSearchTool`, `ReportMetricsTool`, and `FailureSimulator` code paths with recorded HTTP/LLM fixtures (no live API keys were present in this offline environment).

## Command

```bash
python3 -m agent_cli --simulate-failure --failure-mode mixed
```

## CLI Output & Final Report

```text
[INIT] Goal: Research and summarize the top 3 developments in AI agents from the last week
[INIT] LLM: openai:gpt-4o-mini | simulate_failure=True (mixed)
========================================================================
[PLAN] Step-by-step execution plan (generated prior to tool execution)
Goal: Research and summarize the top 3 developments in AI agents from the last week
Planner Reasoning: Query recent AI agent releases and protocol benchmarks across two search steps, then run report_metrics to record reliability and source stats.
------------------------------------------------------------------------
  Step 1: Search recent AI agent framework releases
    Tool:      web_search
    Args:      {"query": "AI agent frameworks release last week", "max_results": 3, "days": 7}
    Rationale: Find latest framework and SDK announcements.
    Expected:  Search results on agent frameworks.
  Step 2: Search recent AI agent protocol and evaluation updates
    Tool:      web_search
    Args:      {"query": "AI agents MCP reliability benchmark", "max_results": 3, "days": 7}
    Rationale: Find latest standards and evaluation reports.
    Expected:  Search results on protocols and benchmarks.
  Step 3: Compute execution metrics and save JSON summary
    Tool:      report_metrics
    Args:      {"recency_days": 7, "save_json": true}
    Rationale: Quantify failures, retries, and source coverage.
    Expected:  Structured JSON metrics artifact.
========================================================================

[EXEC] Step 1: Search recent AI agent framework releases (web_search)
  [WARN] Failure simulated via --simulate-failure (timeout).
  [FAIL] Attempt 1/3 [SimulatedTimeoutError]: Simulated network timeout after 10.0s while contacting search API.
  [RETRY] Waiting 0.50s before retry attempt 2...
  [OK] Step 1 recovered (2 results via tavily) [0.2ms]

[EXEC] Step 2: Search recent AI agent protocol and evaluation updates (web_search)
  [WARN] Injected corrupted response payload via --simulate-failure.
  [FAIL] Attempt 1/3 [InvalidResponseError]: Malformed JSON from tavily: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
  [RETRY] Waiting 0.50s before retry attempt 2...
  [WARN] Injected corrupted response payload via --simulate-failure.
  [FAIL] Attempt 2/3 [InvalidResponseError]: Malformed JSON from tavily: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
  [RETRY] Waiting 1.00s before retry attempt 3...
  [WARN] Injected corrupted response payload via --simulate-failure.
  [FAIL] Attempt 3/3 [InvalidResponseError]: Malformed JSON from tavily: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
  [ADAPT] Consulting LLM recovery planner for Step 2...
  [PLAN ADAPTED] Action=retry_modified | Reason: Primary search backend returned malformed JSON across all retries; adapt by switching to a simplified query on the public fallback provider.
  [EXEC ADAPTED] web_search args={"query": "AI agents MCP", "max_results": 3, "days": 7, "provider_preference": "public_fallback"}
  [WARN] Using unauthenticated Hacker News Algolia public fallback as requested.
  [OK] Adapted Step 2 succeeded [0.1ms]

[EXEC] Step 3: Compute execution metrics and save JSON summary (report_metrics)
  [OK] Step 3 succeeded [0.2ms]

[SYNTHESIS] Generating final structured Markdown report...

# Agent Execution Report

## 1. Goal & Run Metadata
- **Goal:** Research and summarize the top 3 developments in AI agents from the last week
- **Run ID:** `run_20261130_081734`
- **Generated:** 2026-11-30 08:17:34 UTC
- **LLM:** `openai:gpt-4o-mini`
- **Failure Simulation:** `enabled (mode=mixed)`
- **Total Duration:** 0.00s

## 2. Execution Plan & Rationale
**Planner Reasoning:** Query recent AI agent releases and protocol benchmarks across two search steps, then run report_metrics to record reliability and source stats.

| Step | Tool | Purpose / Rationale | Expected Output |
| --- | --- | --- | --- |
| 1. Search recent AI agent framework releases | `web_search` | Find latest framework and SDK announcements. | Search results on agent frameworks. |
| 2. Search recent AI agent protocol and evaluation updates | `web_search` | Find latest standards and evaluation reports. | Search results on protocols and benchmarks. |
| 3. Compute execution metrics and save JSON summary | `report_metrics` | Quantify failures, retries, and source coverage. | Structured JSON metrics artifact. |

## 3. Execution Trace, Failures & Recovery
| Step | Tool | Status | Attempts | Recovery / Notes |
| --- | --- | --- | --- | --- |
| 1 | `web_search` | **recovered** | 2 | Succeeded on retry attempt 2/3 after transient failure. |
| 2 | `web_search` | **adapted** | 4 | Adapted via retry_modified (web_search): Primary search backend returned malformed JSON across all retries; adapt by switching to a simplified query on the public fallback provider. |
| 3 | `report_metrics` | **succeeded** | 1 | Completed normally (local_metrics) |

### Logged Failures & Warnings
- **Step 1 (`web_search`):** Attempt 1/3 [SimulatedTimeoutError]: Simulated network timeout after 10.0s while contacting search API.
- **Step 2 (`web_search`):** Attempt 1/3 [InvalidResponseError]: Malformed JSON from tavily: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
- **Step 2 (`web_search`):** Attempt 2/3 [InvalidResponseError]: Malformed JSON from tavily: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
- **Step 2 (`web_search`):** Attempt 3/3 [InvalidResponseError]: Malformed JSON from tavily: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
- **Step 2 warning:** Using unauthenticated Hacker News Algolia public fallback as requested.

## 4. Findings
### Top 3 Verified Developments (Recovered Run)

1. **Declarative Tool Sandboxes v2** ([Agent Runtime Blog](https://agentruntime.example.com/sandbox-v2), 2026-11-26): Retrieved after Step 1 recovered from a simulated timeout on retry attempt 2.
2. **Resumable Multi-Agent Checkpoints** ([Workflows Engineering](https://workflows.example.org/checkpoints), 2026-11-25): Enables stateful pause/resume across tool failures.
3. **MCP Conformance & Latency Benchmark** ([Hacker News Discussion](https://news.ycombinator.com/item?id=99001), 2026-11-24): Retrieved via adapted fallback search after Step 2 encountered persistent malformed JSON.

## 5. Metrics & Artifacts
- **Steps Executed:** 3
- **Total Attempts / Retries:** 7 / 4
- **Total Errors Logged:** 4
- **Total Tool Latency:** 0.55 ms
- **Raw Search Results:** 3
- **Unique URLs / Domains:** 3 / 3
- **Dated Results Within 7d Window:** 3
- **Domain Breakdown:** `{"agentruntime.example.com": 1, "workflows.example.org": 1, "news.ycombinator.com": 1}`
- **Report Artifact:** `outputs/run_20261130_081734_report.md`
- **Metrics Artifact:** `outputs/run_20261130_081734_metrics.json`
```
