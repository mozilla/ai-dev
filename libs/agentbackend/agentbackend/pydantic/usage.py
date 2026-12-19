"""Run-usage snapshot/delta helpers for pydantic-ai agent runs."""

from __future__ import annotations

from pydantic_ai import RunUsage, UsageLimits

from ..usage import TokenUsage


def snapshot_usage(usage: RunUsage) -> RunUsage:
    """Return a frozen copy of *usage* for delta accounting across retries."""
    return RunUsage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_write_tokens=usage.cache_write_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        requests=usage.requests,
    )


def delta_usage(after: RunUsage, before: RunUsage) -> RunUsage:
    """Compute per-request usage by subtracting the pre-run snapshot."""
    return RunUsage(
        input_tokens=after.input_tokens - before.input_tokens,
        output_tokens=after.output_tokens - before.output_tokens,
        cache_write_tokens=after.cache_write_tokens - before.cache_write_tokens,
        cache_read_tokens=after.cache_read_tokens - before.cache_read_tokens,
        requests=after.requests - before.requests,
    )


def usage_limits(max_turns: int | None) -> UsageLimits:
    """Build pydantic-ai UsageLimits from a turn cap.

    An absent or non-positive cap is uncapped.
    """
    if max_turns is None or max_turns <= 0:
        return UsageLimits(request_limit=None)
    return UsageLimits(request_limit=max_turns)


def to_token_usage(usage: RunUsage) -> TokenUsage:
    """Convert a pydantic-ai RunUsage into a backend-agnostic TokenUsage."""
    return TokenUsage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
        requests=usage.requests,
    )
