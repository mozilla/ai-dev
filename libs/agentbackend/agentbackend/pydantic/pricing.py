"""Price individual model responses, including delegated agents' responses."""

from __future__ import annotations

from typing import TYPE_CHECKING, override

from pydantic_ai.capabilities import AbstractCapability

from ..cost import request_cost
from ..events import Usage
from ..usage import TokenUsage

if TYPE_CHECKING:
    from pydantic_ai import RunContext
    from pydantic_ai.messages import ModelResponse
    from pydantic_ai.models import ModelRequestContext

    from ..event_log import EventDispatcher
    from ..state import AgentState


class RequestPricing(AbstractCapability[None]):
    """Accumulate request costs without pricing the whole run as one prompt.

    Tokens still come from the runner's shared RunUsage, which also enforces
    the request budget across delegates. This capability owns only dollars
    and the per-response usage log, so those tokens are not counted twice.
    """

    def __init__(
        self, model: str, state: AgentState, dispatcher: EventDispatcher
    ) -> None:
        self._model = model
        self._state = state
        self._dispatcher = dispatcher

    def for_model(self, model: str) -> RequestPricing:
        """Share accounting with a delegate while using its own model's rates."""
        return RequestPricing(model, self._state, self._dispatcher)

    @override
    async def after_model_request(
        self,
        ctx: RunContext[None],
        *,
        request_context: ModelRequestContext,
        response: ModelResponse,
    ) -> ModelResponse:
        raw = response.usage
        usage = TokenUsage(
            input_tokens=raw.input_tokens,
            output_tokens=raw.output_tokens,
            cache_read_tokens=raw.cache_read_tokens,
            cache_write_tokens=raw.cache_write_tokens,
            requests=1,
        )
        cost = request_cost(self._model, usage)
        if cost is not None:
            self._state.total_cost_usd += cost
        self._dispatcher.emit(
            Usage(usage=usage, cost_usd=cost, model=self._model),
            turn=self._state.turn_count,
        )
        return response
