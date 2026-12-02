# Agentic Research CLI (`agent-cli`)

A small, modular Python CLI agent that decomposes a natural-language research goal using LLM reasoning, prints a step-by-step execution plan **before** invoking any tools, executes live web search and structured metrics tools, recovers gracefully from simulated or real tool failures, and outputs a final structured Markdown report.

## Key Capabilities

- **LLM Plan-Before-Execute:** Decomposes any goal into typed `PlanStep`s (with rationale and expected output) and prints the full plan prior to tool execution.
- **Two Distinct Tools:**
  1. `web_search` — Live search via **Tavily** (`TAVILY_API_KEY`) or **Serper** (`SERPER_API_KEY`), with strict JSON/schema validation and an explicit warning + unauthenticated Hacker News Algolia fallback when no search API key is set.
  2. `report_metrics` — Deterministic helper that deduplicates URLs, counts recency-window coverage, computes domain/reliability metrics, and saves structured JSON artifacts.
- **Resilience & Failure Simulation (`--simulate-failure`):** Supports `--failure-mode mixed|timeout|invalid_response`. Transient errors trigger exponential-backoff retries; persistent failures or unknown tools invoke an LLM recovery replanner (`retry_modified`, `skip_and_continue`, or `abort_with_report`) instead of crashing.
- **Minimal Dependencies:** Only `requests` at runtime (plus Python standard library). Supports OpenAI-compatible APIs, Google Gemini, and Anthropic Claude.

## Architecture Overview

See [ARCHITECTURE.md](ARCHITECTURE.md) and [architecture.svg](architecture.svg) for the full component breakdown and diagrams.

```mermaid
flowchart TD
    CLI["CLI (cli.py) + Config (config.py)"] --> Plan["1. LLM Planner (create_plan)"]
    Plan --> PrintPlan["Print Step-by-Step Plan"]
    PrintPlan --> ExecLoop["2. Execute & Recover Loop"]
    ExecLoop --> Tools["Tools: web_search / report_metrics"]
    Tools -- "Transient Error" --> Retry["Exponential Backoff Retry"] --> Tools
    Tools -- "Persistent Error / Invalid Schema" --> Replan["LLM Replanner (retry_modified / skip / abort)"] --> ExecLoop
    ExecLoop --> Metrics["Ensure report_metrics Artifact"]
    Metrics --> Synth["3. LLM Grounded Synthesis"]
    Synth --> Report["Markdown Report + JSON Metrics"]
```

## Setup

Requires **Python 3.10+**.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Optional editable install for the `agent-cli` entrypoint:
pip install -e .
```

## Environment Variables

Copy `.env.example` to `.env` (or export variables directly in your shell):

```bash
cp .env.example .env
```

| Variable | Required? | Description |
| --- | --- | --- |
| `OPENAI_API_KEY` | One LLM key required | API key for OpenAI or an OpenAI-compatible endpoint |
| `GEMINI_API_KEY` | One LLM key required | API key for Google Gemini (`GOOGLE_API_KEY` also accepted) |
| `ANTHROPIC_API_KEY` | One LLM key required | API key for Anthropic Claude Messages API |
| `LLM_PROVIDER` | Optional | Force `openai`, `gemini`, or `anthropic` (auto-detected if omitted) |
| `LLM_MODEL` | Optional | Override default model (`gpt-4o-mini` / `gemini-2.5-flash` / `claude-3-5-haiku-latest`) |
| `OPENAI_BASE_URL` | Optional | Custom OpenAI-compatible base URL (e.g., local Ollama/vLLM) |
| `TAVILY_API_KEY` | Recommended | Primary live web search API key (`https://tavily.com`) |
| `SERPER_API_KEY` | Optional | Secondary live web search API key (`https://serper.dev`) |

> If neither `TAVILY_API_KEY` nor `SERPER_API_KEY` is configured, `web_search` emits an explicit warning and falls back to the unauthenticated Hacker News Algolia search API so you can still observe live behavior without crashing.

## Running the CLI

```bash
# 1. Run with the default goal:
#    "Research and summarize the top 3 developments in AI agents from the last week"
python3 -m agent_cli

# 2. Run with a custom goal (positional or --goal)
python3 -m agent_cli --goal "Compare recent MCP server security best practices from the last week"

# 3. Deliberately inject failures (mixed: timeout on step 1 + corrupted JSON on step 2)
python3 -m agent_cli --simulate-failure

# 4. Target a specific failure mode or LLM provider/model
python3 -m agent_cli --simulate-failure --failure-mode invalid_response --provider gemini --model gemini-2.5-flash
```

Each run prints the plan, execution trace, and final Markdown report to stdout, and saves artifacts to `outputs/` (configurable via `--output-dir`):
- `outputs/run_<timestamp>_report.md`
- `outputs/run_<timestamp>_metrics.json`

## Running Tests & Viewing Sample Transcripts

Run the unit test suite (offline, uses mocked HTTP & scripted LLM doubles):

```bash
python3 -m unittest discover -s tests -v
```

Sample run transcripts are saved in [examples/](examples/README.md):
- [examples/sample_normal_run.md](examples/sample_normal_run.md)
- [examples/sample_failure_recovery.md](examples/sample_failure_recovery.md)
- [examples/sample_missing_key_fallback.md](examples/sample_missing_key_fallback.md)

## Project Structure

```text
Assignment/
├── agent_cli/
│   ├── __init__.py
│   ├── __main__.py
│   ├── agent.py              # Plan-Execute-Recover-Synthesize loop
│   ├── cli.py                # CLI parsing and wiring
│   ├── config.py             # .env + env var validation
│   ├── llm.py                # OpenAI-compatible & Gemini HTTP adapters + JSON repair
│   ├── models.py             # Typed dataclasses
│   └── tools/
│       ├── base.py           # Tool ABC, ToolRegistry, FailureSimulator
│       ├── web_search.py     # Tavily/Serper live search + fallback + schema validation
│       └── report_metrics.py # Deterministic metrics & JSON artifact helper
├── examples/                 # Sample transcripts + offline generator script
├── tests/                    # unittest suite
├── ARCHITECTURE.md           # Control-flow diagrams and module table
├── WRITEUP.md                # Concise (<1 page) design & trade-off write-up
├── pyproject.toml
├── requirements.txt
└── .env.example
```
