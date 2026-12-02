# Sample Run Transcripts

This directory contains three sample execution transcripts showing the CLI output, pre-execution plan, tool execution logs, failure/recovery handling, and final structured Markdown reports:

1. [sample_normal_run.md](sample_normal_run.md) — Standard execution for the default goal (`"Research and summarize the top 3 developments in AI agents from the last week"`).
2. [sample_failure_recovery.md](sample_failure_recovery.md) — Execution with `--simulate-failure --failure-mode mixed`, demonstrating:
   - Step 1 failing with `SimulatedTimeoutError` and recovering automatically via exponential-backoff retry (`recovered`).
   - Step 2 receiving corrupted JSON (`InvalidResponseError`), exhausting retries, consulting the LLM recovery planner, and adapting via `retry_modified` (`adapted`).
3. [sample_missing_key_fallback.md](sample_missing_key_fallback.md) — Custom goal run when neither `TAVILY_API_KEY` nor `SERPER_API_KEY` is configured, showing the explicit missing-key warning and degraded public fallback (`hackernews_fallback`).

> **How these files were generated:** They were produced by running `python3 examples/generate_samples.py`, which drives the real `ResearchAgent`, `WebSearchTool`, `ReportMetricsTool`, and `FailureSimulator` code against recorded HTTP/LLM fixtures (because no live API keys were present in the offline build environment). To generate a live transcript with your own keys, set `OPENAI_API_KEY` (or `GEMINI_API_KEY`) and `TAVILY_API_KEY` in `.env` and run `python3 -m agent_cli`.
