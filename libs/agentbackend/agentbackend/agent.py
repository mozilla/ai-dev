"""The Agent facade: one public type over every backend, plus backend selection."""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

from .base import AgentError, looks_like_refusal
from .event_log import EventDispatcher, JsonlTraceSink, LoggerSink
from .options import Backend
from .state import AgentState

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import BaseModel

    from .base import AbstractAgent
    from .event_log import EventSink
    from .options import AgentOptions

logger = logging.getLogger(__name__)

# Times one run() call resumes past a policy refusal before giving up. Bounded
# so a hard content flag cannot ping-pong forever on the caller's budget.
_REFUSAL_RECOVERY_ATTEMPTS = 3


class Agent[OutputT: BaseModel]:
    """A unified agent interface supporting multiple backends."""

    def __init__(
        self,
        options: AgentOptions[OutputT],
        *,
        log_path: Path | None = None,
    ) -> None:
        """Build the agent for the supplied backend.

        Args:
            options: Options for the agent.
            log_path: Destination for this agent's JSONL trace, or None for
                logger-only output.
        """
        self._options = options
        self._closed = False
        self._state = AgentState()
        self._dispatcher = EventDispatcher(_make_sinks(log_path, options))
        try:
            self._impl: AbstractAgent[OutputT] = _build_impl(
                options,
                self._state,
                self._dispatcher,
            )
        except BaseException:
            with contextlib.suppress(BaseException):
                self._dispatcher.close()
            raise

    @classmethod
    def _wrap[T: BaseModel](
        cls,
        impl: AbstractAgent[T],
        *,
        options: AgentOptions[T],
        state: AgentState,
        dispatcher: EventDispatcher,
    ) -> Agent[T]:
        """Build a facade around an already-constructed backend, skipping dispatch.

        Args:
            impl: The backend the facade delegates to.
            options: The child agent's options, held so close can reach its hooks.
            state: Per-agent accounting the backend mutates.
            dispatcher: Event dispatcher the backend emits through.
        """
        agent: Agent[T] = Agent.__new__(Agent)
        agent._impl = impl
        agent._options = options
        agent._closed = False
        agent._state = state
        agent._dispatcher = dispatcher
        return agent

    @property
    def state(self) -> AgentState:
        """This agent's accounting, for the caller to roll into run totals."""
        return self._state

    def close(self) -> None:
        """Close this agent's event sinks and fold any turn-hook cost in.

        Closes each turn hook that owns resources and folds its accounting into
        this agent's own state, so the unchanged loop_state.absorb(agent.state)
        carries hook spend into the run total. Idempotent: folding mutates
        state, so a repeat call must not double-count.
        """
        if self._closed:
            return
        self._closed = True
        self._dispatcher.close()
        for hook in self._options.turn_hooks:
            hook_close = getattr(hook, "close", None)
            if hook_close is not None:
                hook_close()
            hook_state = getattr(hook, "state", None)
            if hook_state is not None:
                self._state.absorb(hook_state)

    def __enter__(self) -> Agent[OutputT]:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    async def run(self, prompt: str) -> OutputT | None:
        """Run one agent turn and return its parsed structured output.

        Returns ``None`` when the turn ends without a result but not in error,
        such as reaching the turn limit or producing no output.

        A run that fails with a policy refusal is resumed in place: the
        options' ``refusal_recovery_prompt`` (the authorization context the
        system prompt already carries, plus a resume instruction) is sent as
        the next turn of the same conversation, up to
        ``_REFUSAL_RECOVERY_ATTEMPTS`` times per call.

        Raises:
            AgentError: If the run fails.
        """
        recoveries = 0
        while True:
            try:
                return await self._impl.run(prompt)
            except AgentError as exc:
                recovery = self._options.refusal_recovery_prompt
                if (
                    recovery is None
                    or recoveries >= _REFUSAL_RECOVERY_ATTEMPTS
                    or not looks_like_refusal(str(exc))
                ):
                    raise
                recoveries += 1
                logger.warning(
                    "Refusal detected (%s); re-injecting the authorization"
                    " context and resuming (%d/%d)",
                    exc,
                    recoveries,
                    _REFUSAL_RECOVERY_ATTEMPTS,
                )
                prompt = recovery

    def fork[NewT: BaseModel](
        self,
        *,
        options: AgentOptions[NewT],
        log_path: Path | None = None,
    ) -> Agent[NewT]:
        """Build a new agent seeded with this agent's conversation.

        The child gets its own per-agent accounting and event dispatcher.

        Args:
            options: Full options for the child agent.
            log_path: Destination for the child's JSONL trace, or None for
                logger-only output.

        Raises:
            EmptyHistoryError: If this agent has no conversation to continue.
            ValueError: If the child selects a different backend.
        """
        if options.backend is not self._options.backend:
            raise ValueError(
                "cannot fork an agent using a different backend: "
                f"{self._options.backend.value} -> {options.backend.value}"
            )
        state = AgentState()
        dispatcher = EventDispatcher(_make_sinks(log_path, options))
        try:
            impl = self._impl.fork(
                options=options,
                state=state,
                dispatcher=dispatcher,
            )
        except BaseException:
            with contextlib.suppress(BaseException):
                dispatcher.close()
            raise
        return Agent._wrap(impl, options=options, state=state, dispatcher=dispatcher)


def _make_sinks[OutputT: BaseModel](
    log_path: Path | None, options: AgentOptions[OutputT]
) -> list[EventSink]:
    """Build one agent's sinks: a logger sink, plus a trace sink when asked.

    Args:
        log_path: Destination for the JSONL trace, or None for logger-only output.
        options: The agent's options, read for its log label and verbosity.
    """
    sinks: list[EventSink] = [
        LoggerSink(options.label, log_tool_io=options.log_tool_io)
    ]
    if log_path is not None:
        sinks.append(JsonlTraceSink(log_path))
    return sinks


def _build_impl[OutputT: BaseModel](
    options: AgentOptions[OutputT],
    state: AgentState,
    dispatcher: EventDispatcher,
) -> AbstractAgent[OutputT]:
    """Construct the concrete backend agent selected by *options*."""
    match options.backend:
        # Deferred so selecting one backend never imports another's SDK.
        # pylint: disable=import-outside-toplevel
        case Backend.PYDANTIC_AI:
            from .pydantic import PydanticAIAgent

            return PydanticAIAgent(options, state, dispatcher)
        case Backend.NATIVE:
            provider = options.model.provider
            if provider == "anthropic":
                from .anthropic.agent import AnthropicAgent

                return AnthropicAgent(options, state, dispatcher)
            if provider == "openai-responses":
                from .codex.agent import CodexAgent

                return CodexAgent(options, state, dispatcher)
            raise NotImplementedError(
                f"native backend has no engine for provider {provider!r}"
            )
        case _:
            raise ValueError(f"unsupported backend: {options.backend!r}")
