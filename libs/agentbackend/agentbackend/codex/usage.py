"""Adapt Codex SDK token-usage breakdowns to the shared TokenUsage."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..usage import TokenUsage

if TYPE_CHECKING:
    from openai_codex.generated.v2_all import TokenUsageBreakdown


def to_token_usage(breakdown: TokenUsageBreakdown, requests: int) -> TokenUsage:
    """Convert a Codex ``TokenUsageBreakdown`` into a TokenUsage.

    OpenAI reports ``input_tokens`` as the full prompt count with
    ``cached_input_tokens`` as the cached subset, so cache reads are carried
    separately (not folded into input) for genai-prices. This SDK breakdown
    exposes no cache-write count, so ``cache_write_tokens`` stays zero;
    this does not establish whether the provider charges for writes.
    Reasoning tokens are reported apart from ``output_tokens`` but billed as
    output, so they are folded into the output count for cost.

    Args:
        breakdown: A Codex per-turn or cumulative usage breakdown.
        requests: Number of model requests the usage covers.
    """
    return TokenUsage(
        input_tokens=breakdown.input_tokens,
        output_tokens=breakdown.output_tokens + breakdown.reasoning_output_tokens,
        cache_read_tokens=breakdown.cached_input_tokens,
        cache_write_tokens=0,
        requests=requests,
    )
