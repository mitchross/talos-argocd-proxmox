"""
title: Tokens Per Second
author: vanillax
version: 1.2.0
description: Injects response_token/s + prompt_token/s into streamed usage stats for llama.cpp (timings) and vLLM (usage counts).
"""

import time

from pydantic import BaseModel, Field


def _format_duration(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 3600}h{(s % 3600) // 60}m{s % 60}s"


class Filter:
    class Valves(BaseModel):
        priority: int = Field(default=0, description="Filter processing order")

    def __init__(self):
        self.valves = self.Valves()
        self._t_start = {}  # message_id -> inlet (request start) time
        self._t_first = {}  # message_id -> first stream chunk time
        self._final_usage_emitted = {}  # message_id -> timestamp when final usage was emitted

    def _prune(self, now):
        # Aborted/errored streams never hit the usage chunk; drop stale entries.
        for d in (self._t_start, self._t_first, self._final_usage_emitted):
            for k in [k for k, t in d.items() if now - t > 3600]:
                d.pop(k, None)

    def inlet(self, body: dict, __metadata__=None) -> dict:
        now = time.time()
        self._prune(now)
        mid = (__metadata__ or {}).get("message_id")
        if mid:
            self._t_start[mid] = now
            self._t_first.pop(mid, None)
            self._final_usage_emitted.pop(mid, None)
        return body

    def stream(self, event: dict, __metadata__=None) -> dict:
        if not isinstance(event, dict):
            return event
        now = time.time()
        mid = (__metadata__ or {}).get("message_id") or event.get("id")
        if mid and mid not in self._t_first:
            self._t_first[mid] = now

        timings = event.get("timings")
        if isinstance(timings, dict) and timings:
            # llama-server emits server-measured timings on the final chunk,
            # with or without stream_options.include_usage.
            usage = event.get("usage")
            if not isinstance(usage, dict):
                usage = {}
                event["usage"] = usage
            prompt_n = timings.get("prompt_n")
            cache_n = timings.get("cache_n") or 0
            predicted_n = timings.get("predicted_n")
            if prompt_n is not None and not usage.get("prompt_tokens"):
                usage["prompt_tokens"] = prompt_n + cache_n
            if predicted_n is not None and not usage.get("completion_tokens"):
                usage["completion_tokens"] = predicted_n
            if timings.get("predicted_per_second") is not None:
                usage["response_token/s"] = round(float(timings["predicted_per_second"]), 2)
            if timings.get("prompt_per_second") is not None:
                usage["prompt_token/s"] = round(float(timings["prompt_per_second"]), 2)
            prompt_ms = timings.get("prompt_ms")
            predicted_ms = timings.get("predicted_ms")
            self._t_first.pop(mid, None)
            t_start = self._t_start.pop(mid, None)
            if isinstance(prompt_ms, (int, float)) and isinstance(predicted_ms, (int, float)):
                usage["approximate_total"] = _format_duration((prompt_ms + predicted_ms) / 1000.0)
            elif t_start is not None:
                usage["approximate_total"] = _format_duration(now - t_start)
            return event

        usage = event.get("usage")
        if not usage:
            return event

        # vLLM --enable-force-include-usage puts RUNNING usage on every delta
        # chunk; Open WebUI's merge_usage sums those. Keep only one final usage
        # chunk (finish_reason or usage-only), never both.
        choices = event.get("choices") or []
        if choices and not any(c.get("finish_reason") for c in choices if isinstance(c, dict)):
            event.pop("usage", None)
            return event
        if mid and mid in self._final_usage_emitted:
            event.pop("usage", None)
            return event
        if mid:
            self._final_usage_emitted[mid] = now

        completion = usage.get("completion_tokens") or 0
        t_first = self._t_first.pop(mid, None)
        t_start = self._t_start.pop(mid, None)
        # first chunk arrives after prefill, so first->last spans the decode phase
        if completion and t_first and now > t_first:
            usage["response_token/s"] = round(completion / (now - t_first), 2)
        prompt = usage.get("prompt_tokens") or 0
        if prompt and t_start and t_first and t_first > t_start:
            usage["prompt_token/s"] = round(prompt / (t_first - t_start), 2)
        if t_start:
            usage["approximate_total"] = _format_duration(now - t_start)
        return event
