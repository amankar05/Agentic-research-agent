"""Structured metrics and artifact persistence tool."""

from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agent_cli.models import ToolResult
from agent_cli.tools.base import Tool, ToolContext


def _is_within_days(raw_date: Any, days: int, now: datetime) -> bool:
    """Best-effort check whether an ISO-like date string falls within the last N days."""
    if not raw_date or not isinstance(raw_date, str):
        return False
    text = raw_date.strip()
    if not text:
        return False
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        for fmt in ("%Y-%m-%d", "%a, %d %b %Y %H:%M:%S %Z"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                parsed = None
        if parsed is None:
            return False

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed >= (now - timedelta(days=days))


def compute_run_metrics(
    context: ToolContext,
    *,
    recency_days: int = 7,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute deterministic execution, reliability, and source-diversity metrics."""
    current_time = now or datetime.now(timezone.utc)

    unique_sources: dict[str, dict[str, Any]] = {}
    domain_counts: Counter[str] = Counter()
    provider_counts: Counter[str] = Counter()
    recent_count = 0
    snippet_lengths: list[int] = []

    for item in context.collected_results:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        domain = str(item.get("domain") or "unknown")
        provider = str(item.get("provider") or "unknown")
        snippet = str(item.get("snippet") or "")

        if url not in unique_sources:
            unique_sources[url] = {
                "title": item.get("title", ""),
                "url": url,
                "domain": domain,
                "published_date": item.get("published_date"),
                "provider": provider,
                "query": item.get("query", ""),
            }
            domain_counts[domain] += 1
            provider_counts[provider] += 1
            snippet_lengths.append(len(snippet))
            if _is_within_days(item.get("published_date"), recency_days, current_time):
                recent_count += 1

    status_counts = Counter(record.status for record in context.records)
    total_attempts = sum(record.attempts for record in context.records)
    total_retries = sum(max(0, record.attempts - 1) for record in context.records)
    total_failures = sum(len(record.errors) for record in context.records)
    total_latency_ms = round(
        sum(record.result.latency_ms for record in context.records if record.result is not None),
        2,
    )

    avg_snippet_chars = (
        round(sum(snippet_lengths) / len(snippet_lengths), 1) if snippet_lengths else 0.0
    )

    return {
        "run_id": context.run_id,
        "goal": context.goal,
        "generated_at_utc": current_time.isoformat(),
        "execution": {
            "steps_executed_so_far": len(context.records),
            "status_breakdown": dict(status_counts),
            "total_attempts": total_attempts,
            "total_retries": total_retries,
            "total_errors_logged": total_failures,
            "total_tool_latency_ms": total_latency_ms,
        },
        "research": {
            "raw_results_collected": len(context.collected_results),
            "unique_urls": len(unique_sources),
            "unique_domains": len(domain_counts),
            "recent_results_within_window": recent_count,
            "recency_window_days": recency_days,
            "avg_snippet_chars": avg_snippet_chars,
            "domain_breakdown": dict(domain_counts.most_common()),
            "provider_breakdown": dict(provider_counts.most_common()),
        },
        "sources": list(unique_sources.values()),
    }


class ReportMetricsTool(Tool):
    """Computes summary metrics over collected findings and saves structured JSON output."""

    name = "report_metrics"
    description = (
        "Aggregate collected research sources, deduplicate URLs, compute execution/reliability "
        "metrics, and persist a structured JSON metrics summary to the output directory."
    )
    parameters_schema = {
        "recency_days": "integer (optional, default 7) - window for counting recent dated sources",
        "save_json": "boolean (optional, default true) - write structured metrics JSON artifact",
    }

    def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        """Compute metrics and optionally persist them as a JSON artifact."""
        started = time.perf_counter()
        try:
            recency_days = max(1, min(365, int(args.get("recency_days", 7))))
        except (TypeError, ValueError) as exc:
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=f"Invalid recency_days parameter: {exc}",
                error_type="ValidationError",
                retryable=False,
            )

        raw_save = args.get("save_json", True)
        save_json = raw_save if isinstance(raw_save, bool) else str(raw_save).lower() != "false"

        metrics = compute_run_metrics(context, recency_days=recency_days)
        saved_path: str | None = None

        if save_json:
            out_dir = Path(context.output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{context.run_id or 'run'}_metrics.json"
            target = out_dir / filename
            target.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
            saved_path = str(target)

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return ToolResult(
            tool_name=self.name,
            success=True,
            data={
                "metrics": metrics,
                "metrics_file": saved_path,
            },
            provider_used="local_metrics",
            latency_ms=latency_ms,
        )

