"""Token use and API cost of each run, at the list prices in config/prices.toml.

One row per run, over all of its parts (a resumed run has one part per start).

Claude Code. Each part saves its session under harness*/projects/, and a resumed
part's session holds the conversation so far, so every assistant message is
counted once, by message ID, across all parts. Each message's usage is that of
one API request. Where no session file was saved, the run falls back to the
list-price totals Claude Code reports at the end of each part (`modelUsage`
and `total_cost_usd`), which match the session-file count where both exist.

Codex. Each part saves rollouts under harness*/sessions/, whose `token_count`
events carry cumulative totals for the session and the usage of the latest
request. Events are deduplicated by cumulative total and priced request by
request, so that the long-context tier (OpenAI) and peak hours (DeepSeek) are
applied per request. Where no rollout was saved, the run totals at the end of
the transcript (`turn.completed`) are used.
"""

from __future__ import annotations

import csv
import json
import re
import tomllib
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from . import ROOT
from .plan import Run
from .run import run_dir
from .setups import load_setups

PRICES_PATH = ROOT / "config" / "prices.toml"
MILLION = 1_000_000

FIELDS = [
    "run_id", "setup", "model", "condition", "case_id", "replicate", "status", "seconds",
    "requests", "input_tokens", "cached_input_tokens", "cache_write_tokens", "output_tokens",
    "long_context_requests", "cost_usd", "source",
]


def load_prices(path: Path = PRICES_PATH) -> dict[str, Any]:
    return tomllib.loads(path.read_text())


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _peak(when: datetime, hours: list[list[int]], holidays: list[str] = ()) -> bool:
    if when.date().isoformat() in holidays:
        return False
    return when.weekday() < 5 and any(start <= when.hour < end for start, end in hours)


# ---------------------------------------------------------------------------
# Claude Code
# ---------------------------------------------------------------------------
def claude_cost(directory: Path, model: str, prices: dict[str, Any]) -> dict[str, Any]:
    p = prices["claude"][model]
    messages: dict[str, dict] = {}
    for path in directory.glob("harness*/projects/**/*.jsonl"):
        for line in path.open(errors="replace"):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            message = event.get("message")
            if event.get("type") == "assistant" and isinstance(message, dict) and message.get("usage"):
                messages[message.get("id") or str(len(messages))] = message["usage"]

    totals = defaultdict(float)
    if messages:
        long_requests = 0
        for usage in messages.values():
            written = usage.get("cache_creation_input_tokens", 0)
            five_minute = (usage.get("cache_creation") or {}).get("ephemeral_5m_input_tokens", 0)
            read = usage.get("cache_read_input_tokens", 0)
            totals["input_tokens"] += usage.get("input_tokens", 0)
            totals["cached_input_tokens"] += read
            totals["cache_write_tokens"] += written
            totals["output_tokens"] += usage.get("output_tokens", 0)
            # Models priced by prompt length bill the whole request at the long rates.
            rate = ""
            if "long_prompt_above" in p and usage.get("input_tokens", 0) + read + written > p["long_prompt_above"]:
                rate = "long_"
                long_requests += 1
            totals["cost_usd"] += (usage.get("input_tokens", 0) * p[rate + "input"]
                                   + five_minute * p[rate + "cache_write_5m"]
                                   + (written - five_minute) * p[rate + "cache_write_1h"]
                                   + read * p[rate + "cache_read"]
                                   + usage.get("output_tokens", 0) * p[rate + "output"]) / MILLION
        return {**totals, "requests": len(messages), "long_context_requests": long_requests, "source": "session"}

    # No session file: Claude Code's own totals for each part.
    for path in directory.glob("transcript*.jsonl"):
        result = None
        for line in path.open(errors="replace"):
            if '"result"' in line:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "result":
                    result = event
        if not result:
            continue
        for usage in (result.get("modelUsage") or {}).values():
            totals["input_tokens"] += usage.get("inputTokens", 0)
            totals["cached_input_tokens"] += usage.get("cacheReadInputTokens", 0)
            totals["cache_write_tokens"] += usage.get("cacheCreationInputTokens", 0)
            totals["output_tokens"] += usage.get("outputTokens", 0)
        totals["cost_usd"] += result.get("total_cost_usd", 0)
        totals["requests"] += result.get("num_turns", 0)
    return {**totals, "long_context_requests": 0, "source": "result" if totals else "none"}


# ---------------------------------------------------------------------------
# Codex
# ---------------------------------------------------------------------------
USAGE_KEYS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")


def _codex_requests(directory: Path) -> tuple[list[tuple[datetime, dict, dict]], str]:
    """(time, usage of the request, usage of the latest request) for each request."""
    sessions: dict[str, dict[int, tuple[str, dict, dict]]] = defaultdict(dict)
    for path in directory.glob("harness*/sessions/**/*.jsonl"):
        match = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$", path.name)
        session = match.group(1) if match else path.name
        for line in path.open(errors="replace"):
            if '"token_count"' not in line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            info = (event.get("payload") or {}).get("info")
            if not info or "total_token_usage" not in info:
                continue
            total = info["total_token_usage"]
            sessions[session][total.get("total_tokens", 0)] = (
                event["timestamp"], total, info.get("last_token_usage") or {})

    requests = []
    for events in sessions.values():
        previous = dict.fromkeys(USAGE_KEYS, 0)
        for key in sorted(events):
            when, total, last = events[key]
            step = {k: total.get(k, 0) - previous[k] for k in USAGE_KEYS}
            previous = {k: total.get(k, 0) for k in USAGE_KEYS}
            if any(step.values()):
                requests.append((_timestamp(when), step, last))
    if requests:
        return requests, "session"

    # No rollout saved: the totals at the end of each transcript, timed at the run's start.
    meta = json.loads((directory / "run.json").read_text())
    for path in directory.glob("transcript*.jsonl"):
        for line in path.open(errors="replace"):
            if '"turn.completed"' in line:
                usage = json.loads(line)["usage"]
                requests.append((_timestamp(meta["started"]), {k: usage.get(k, 0) for k in USAGE_KEYS}, {}))
    return requests, "transcript" if requests else "none"


def codex_cost(directory: Path, model: str, prices: dict[str, Any]) -> dict[str, Any]:
    requests, source = _codex_requests(directory)
    totals = defaultdict(float)
    long_requests = 0
    for when, step, last in requests:
        cached, written = step["cached_input_tokens"], step["cache_write_input_tokens"]
        uncached = step["input_tokens"] - cached - written
        if model in prices["deepseek"]:
            p = prices["deepseek"][model]
            factor = 1.0 if _peak(when, p["peak_hours_utc"], p.get("holidays", [])) else 0.5
            cost = factor * ((uncached + written) * p["input"] + cached * p["cache_read"]
                             + step["output_tokens"] * p["output"])
        elif model in prices.get("deepinfra", {}):
            p = prices["deepinfra"][model]
            cost = (uncached + written) * p["input"] + cached * p["cache_read"] + step["output_tokens"] * p["output"]
        else:
            p = prices["openai"][model]
            if last.get("input_tokens", 0) > prices["openai_long_context"]["long_context_above"]:
                long_requests += 1
                cost = (uncached * p["long_input"] + cached * p["long_cache_read"]
                        + written * p["cache_write"] + step["output_tokens"] * p["long_output"])
            else:
                cost = (uncached * p["input"] + cached * p["cache_read"]
                        + written * p["cache_write"] + step["output_tokens"] * p["output"])
        totals["cost_usd"] += cost / MILLION
        totals["input_tokens"] += step["input_tokens"]
        totals["cached_input_tokens"] += cached
        totals["cache_write_tokens"] += written
        totals["output_tokens"] += step["output_tokens"]
    return {**totals, "requests": len(requests), "long_context_requests": long_requests, "source": source}


# ---------------------------------------------------------------------------
def cost_run(plan: str, run: Run, prices: dict[str, Any], setups=None) -> dict[str, Any]:
    setups = setups or load_setups()
    directory = run_dir(plan, run)
    meta = json.loads((directory / "run.json").read_text()) if (directory / "run.json").exists() else {}
    setup = setups[run.setup]
    row = {"run_id": run.run_id, "setup": run.setup, "model": setup.model, "condition": run.condition,
           "case_id": run.case_id, "replicate": run.replicate, "status": meta.get("status", "pending"),
           "seconds": meta.get("seconds", "")}
    if not meta:
        return {**row, "source": "none"}
    measure = claude_cost if setup.harness == "claude-code" else codex_cost
    result = measure(directory, setup.model, prices)
    for key in ("requests", "input_tokens", "cached_input_tokens", "cache_write_tokens", "output_tokens",
                "long_context_requests"):
        row[key] = int(result.get(key, 0))
    row["cost_usd"] = f"{result.get('cost_usd', 0.0):.6f}"
    row["source"] = result["source"]
    return row


def cost(plan: str, runs: list[Run], out: Path) -> list[dict[str, Any]]:
    prices, setups = load_prices(), load_setups()
    rows = [cost_run(plan, run, prices, setups) for run in runs]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return rows
