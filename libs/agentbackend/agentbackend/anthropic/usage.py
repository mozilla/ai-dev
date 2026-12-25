"""Adapt Claude Agent SDK usage mappings to the shared TokenUsage."""

from __future__ import annotations

from typing import Any

from ..usage import TokenUsage


def to_token_usage(raw: dict[str, Any], requests: int) -> TokenUsage:
    """Convert an SDK usage mapping into a TokenUsage, folding cache into input.

    Args:
        raw: An SDK usage mapping (``input_tokens``, ``cache_creation_input_tokens``,
            ``cache_read_input_tokens``, ``output_tokens``).
        requests: Number of model requests the usage covers.
    """
    # Anthropic-compatible endpoints (OpenRouter) send explicit nulls for
    # fields Anthropic itself always populates, so coerce None as well as
    # absent to 0.
    cache_write = raw.get("cache_creation_input_tokens") or 0
    cache_read = raw.get("cache_read_input_tokens") or 0
    return TokenUsage(
        input_tokens=(raw.get("input_tokens") or 0) + cache_write + cache_read,
        output_tokens=raw.get("output_tokens") or 0,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        requests=requests,
    )


def sum_model_usage(model_usage: dict[str, Any], requests: int) -> TokenUsage:
    """Sum a result's per-model ``modelUsage`` map into a whole-session TokenUsage.

    Unlike ``ResultMessage.usage``, which covers only the main agent loop,
    ``model_usage`` covers every model the session ran (including Task
    subagents), so token totals derived from it reconcile with
    ``total_cost_usd``.

    Args:
        model_usage: Per-model usage mappings keyed by model name, with the
            CLI's camelCase fields (``inputTokens``, ``cacheCreationInputTokens``,
            ``cacheReadInputTokens``, ``outputTokens``).
        requests: Number of model requests the usage covers.
    """
    input_tokens = 0
    output_tokens = 0
    cache_write = 0
    cache_read = 0
    for usage in model_usage.values():
        input_tokens += usage.get("inputTokens") or 0
        output_tokens += usage.get("outputTokens") or 0
        cache_write += usage.get("cacheCreationInputTokens") or 0
        cache_read += usage.get("cacheReadInputTokens") or 0
    return TokenUsage(
        input_tokens=input_tokens + cache_write + cache_read,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        requests=requests,
    )
