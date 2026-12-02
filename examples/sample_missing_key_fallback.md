# Sample Run 3: Missing Search API Key Warning & Public Fallback

> **Note:** Captured by running `examples/generate_samples.py` against the real `ResearchAgent`, `WebSearchTool`, `ReportMetricsTool`, and `FailureSimulator` code paths with recorded HTTP/LLM fixtures (no live API keys were present in this offline environment).

## Command

```bash
python3 -m agent_cli --provider gemini --goal "Summarize recent discussions on local tool-calling LLM agents"
```

## CLI Output & Final Report

```text
[INIT] Goal: Summarize recent discussions on local tool-calling LLM agents
[INIT] LLM: gemini:gemini-2.5-flash | simulate_failure=False (mixed)
========================================================================
[PLAN] Step-by-step execution plan (generated prior to tool execution)
Goal: Summarize recent discussions on local tool-calling LLM agents
Planner Reasoning: Search recent technical discussions on local tool-calling agents and record metrics.
------------------------------------------------------------------------
  Step 1: Search recent discussions on local tool-calling agents
    Tool:      web_search
    Args:      {"query": "local tool-calling LLM agents", "max_results": 3, "days": 7}
    Rationale: Retrieve recent developer threads and benchmarks.
    Expected:  List of relevant recent links.
  Step 2: Compute metrics over retrieved fallback results
    Tool:      report_metrics
    Args:      {"recency_days": 7, "save_json": true}
    Rationale: Record provider fallback usage and source counts.
    Expected:  Structured JSON metrics artifact.
========================================================================

[EXEC] Step 1: Search recent discussions on local tool-calling agents (web_search)
  [WARN] Missing search API key (neither TAVILY_API_KEY nor SERPER_API_KEY is set). Falling back to unauthenticated Hacker News Algolia search API (narrower coverage). Set TAVILY_API_KEY or SERPER_API_KEY in .env for full live web search.
  [OK] Step 1 succeeded (2 results via hackernews_fallback) [0.1ms]

[EXEC] Step 2: Compute metrics over retrieved fallback results (report_metrics)
  [OK] Step 2 succeeded [0.4ms]

[SYNTHESIS] Generating final structured Markdown report...

# Agent Execution Report

## 1. Goal & Run Metadata
- **Goal:** Summarize recent discussions on local tool-calling LLM agents
- **Run ID:** `run_20261130_081734`
- **Generated:** 2026-11-30 08:17:34 UTC
- **LLM:** `gemini:gemini-2.5-flash`
- **Failure Simulation:** `disabled`
- **Total Duration:** 0.00s

## 2. Execution Plan & Rationale
**Planner Reasoning:** Search recent technical discussions on local tool-calling agents and record metrics.

| Step | Tool | Purpose / Rationale | Expected Output |
| --- | --- | --- | --- |
| 1. Search recent discussions on local tool-calling agents | `web_search` | Retrieve recent developer threads and benchmarks. | List of relevant recent links. |
| 2. Compute metrics over retrieved fallback results | `report_metrics` | Record provider fallback usage and source counts. | Structured JSON metrics artifact. |

## 3. Execution Trace, Failures & Recovery
| Step | Tool | Status | Attempts | Recovery / Notes |
| --- | --- | --- | --- | --- |
| 1 | `web_search` | **succeeded** | 1 | Completed normally (hackernews_fallback) |
| 2 | `report_metrics` | **succeeded** | 1 | Completed normally (local_metrics) |

### Logged Failures & Warnings
- **Step 1 warning:** Missing search API key (neither TAVILY_API_KEY nor SERPER_API_KEY is set). Falling back to unauthenticated Hacker News Algolia search API (narrower coverage). Set TAVILY_API_KEY or SERPER_API_KEY in .env for full live web search.

## 4. Findings
### Findings (Degraded Fallback Mode)

- Because neither `TAVILY_API_KEY` nor `SERPER_API_KEY` was configured, `web_search` automatically warned and fell back to the unauthenticated Hacker News Algolia API:
1. **Compact 7B Models Hit 90%+ JSON Schema Compliance for Tool Calls** ([devblog.example.net](https://devblog.example.net/local-tool-calling), 2026-11-27)
2. **Local Sandbox Proxy for Ollama & llama.cpp Agents** ([github.com/example/local-agent-proxy](https://github.com/example/local-agent-proxy), 2026-11-26)

## 5. Metrics & Artifacts
- **Steps Executed:** 2
- **Total Attempts / Retries:** 2 / 0
- **Total Errors Logged:** 0
- **Total Tool Latency:** 0.49 ms
- **Raw Search Results:** 2
- **Unique URLs / Domains:** 2 / 2
- **Dated Results Within 7d Window:** 2
- **Domain Breakdown:** `{"devblog.example.net": 1, "github.com": 1}`
- **Report Artifact:** `outputs/run_20261130_081734_report.md`
- **Metrics Artifact:** `outputs/run_20261130_081734_metrics.json`
```
