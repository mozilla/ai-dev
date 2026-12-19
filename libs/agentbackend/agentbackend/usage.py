"""Provider-neutral token usage accounting primitive.

A leaf module (no intra-package dependencies) so both the event model
(:mod:`agentbackend.events`) and loop state
(:mod:`agentbackend.state`) can share one accounting type without an
import cycle.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TokenUsage:
    """Cumulative token counts across one or more model requests."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    requests: int = 0

    def incr(self, other: TokenUsage) -> None:
        """Add another usage's counts into this one in place.

        Args:
            other: Usage to add into this one.
        """
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens
        self.requests += other.requests
