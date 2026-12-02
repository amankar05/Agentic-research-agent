# Design Write-Up

## Design Decisions

1. **Explicit Plan -> Execute/Recover -> Synthesize Separation:**  
   Rather than an opaque ReAct loop where planning and execution blur together, `ResearchAgent` asks the LLM to produce a typed `ExecutionPlan` first, prints it before any side effects occur, and then steps through it deterministically. This makes agent intent inspectable and auditable before tokens or external API calls are spent.

2. **Minimal, Dependency-Injected HTTP Adapters:**  
   At runtime the package depends only on `requests` and the Python standard library. `LLMClient` (`OpenAICompatibleClient`, `GeminiClient`) and `Tool` (`WebSearchTool`, `ReportMetricsTool`) accept injected HTTP sessions and configuration, avoiding heavy SDK lock-in while remaining straightforward to test offline without monkeypatching internals.

3. **Bounded Retries + LLM Recovery Replanning:**  
   Failures are split into *transient* (timeouts, HTTP 429/5xx) and *persistent/structural* (malformed JSON, unexpected schema, unknown tool names). Transient errors use short exponential-backoff retries. When retries are exhausted—or an error is non-retryable—the agent delegates recovery to a constrained LLM replanner (`retry_modified`, `skip_and_continue`, or `abort_with_report`), logging every error and warning into the final report.

4. **Deterministic Metrics vs. LLM Synthesis:**  
   Counting unique URLs, domain diversity, recency-window coverage, and retry latency is delegated to `report_metrics` in pure Python rather than asking the LLM to count. The LLM only handles semantic tasks (planning, recovery reasoning, and grounded synthesis), reducing hallucinated statistics.

## Limitations

- **Snippet-Level Search Only:** `web_search` relies on search API snippets rather than fetching and parsing full web pages, which limits depth on dense technical posts.
- **Sequential Single-Adaptation Loop:** Steps execute sequentially and each failed step gets at most one LLM-adapted retry (`retry_modified`), rather than spawning parallel sub-queries or multi-step replanning graphs.
- **No Automated Citation Verification:** Synthesis instructs the LLM to cite only observed URLs, but there is no post-generation verifier checking that every claim strictly entails its cited snippet.
- **Offline Sample Fixtures:** Because no live API keys were configured in the build environment, the bundled `examples/` transcripts were captured using recorded HTTP/LLM fixtures via `examples/generate_samples.py`.

## What I Would Do Differently With More Time

- **Full-Page Fetch & Extraction Tool:** Add a `fetch_page` tool (with HTML-to-text extraction, SSRF guards, and domain rate limits) so the agent verifies primary sources instead of relying solely on search snippets.
- **Async Parallel Fan-Out:** Execute independent search steps concurrently with `asyncio`/`httpx` while keeping per-step tracing ordered.
- **Post-Synthesis Faithfulness Check & Live VCR Tests:** Add an automated claim-to-source check before writing the final Markdown report, plus recorded HTTP cassette integration tests against real Tavily/OpenAI/Gemini payloads.
