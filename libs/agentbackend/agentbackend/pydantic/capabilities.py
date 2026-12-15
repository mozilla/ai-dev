"""Provider-specific agent capability resolution and OpenAI stored-chaining probe."""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any, override

from openai import AsyncOpenAI
from pydantic_ai import (
    Agent,
    ModelRetry,
    RunContext,
    ToolDefinition,
    UsageLimitExceeded,
)
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.models.anthropic import AnthropicCompaction
from pydantic_ai.models.openai import (
    OpenAICompaction,
    OpenAIResponsesModel,
    OpenAIResponsesModelSettings,
)
from pydantic_ai.providers.openai import OpenAIProvider

from ..events import SubagentEnded, SubagentStarted

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from openai.auth import WorkloadIdentity
    from pydantic_ai.capabilities import ValidatedToolArgs, WrapToolExecuteHandler
    from pydantic_ai.messages import ToolCallPart

    from ..event_log import EventDispatcher
    from ..model import ModelConfig
    from ..state import AgentState

logger = logging.getLogger(__name__)

# ~80% of the model context: leaves room for the next response without
# triggering compaction so often that recent tool-call evidence is lost.
_ANTHROPIC_COMPACTION_THRESHOLD_DEFAULT = 160_000
_ANTHROPIC_COMPACTION_THRESHOLD_1M = 800_000
_OPENAI_STATELESS_COMPACTION_MESSAGES = 80


@dataclass(frozen=True)
class CapabilityConfig:
    """Resolved provider-specific Agent capabilities."""

    entries: tuple[AbstractCapability[None], ...]
    """Resolved pydantic-ai capabilities."""

    @classmethod
    def resolve(cls, model: ModelConfig) -> CapabilityConfig:
        """Derive Agent capabilities from a resolved model.

        Adds server-side conversation compaction by default (Anthropic at an
        explicit threshold, OpenAI server-side, with a client-side stateless
        fallback on ZDR endpoints); providers without support get none.

        Args:
            model: The resolved model the agent will talk to.
        """
        entries: tuple[AbstractCapability[None], ...] = ()
        if model.provider == "anthropic":
            threshold = (
                _ANTHROPIC_COMPACTION_THRESHOLD_1M
                if model.uses_1m_context
                else _ANTHROPIC_COMPACTION_THRESHOLD_DEFAULT
            )
            entries = (AnthropicCompaction(token_threshold=threshold),)
        elif model.provider == "openai-responses":
            if openai_supports_stored_chaining(model.name, model.workload_identity):
                entries = (OpenAICompaction(),)
            else:
                entries = (
                    OpenAICompaction(
                        stateless=True,
                        message_count_threshold=_OPENAI_STATELESS_COMPACTION_MESSAGES,
                    ),
                )
        # Tool-misuse recovery for every provider.
        return cls(entries=(ToolExecutionRetry(), *entries))


class ToolExecutionRetry(AbstractCapability[None]):
    """Convert an unhandled tool-body exception into a ``ModelRetry`` so the
    model can redo the call instead of the run aborting. Bounded by the
    per-tool ``retries`` budget; exhaustion raises ``UnexpectedModelBehavior``.
    """

    @override
    async def on_tool_execute_error(
        self,
        ctx: RunContext[None],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        error: Exception,
    ) -> Any:
        # Usage limits are terminal; let them propagate, don't retry-loop.
        if isinstance(error, UsageLimitExceeded):
            raise error
        # Keep the traceback at DEBUG; the model only sees the message.
        logger.debug(
            "Tool %r raised; converting to a model retry",
            tool_def.name,
            exc_info=error,
        )
        raise ModelRetry(f"{tool_def.name} raised an error: {error}") from error


class SubagentLifecycle(AbstractCapability[None]):
    """Emit the neutral subagent lifecycle events around each delegation.

    The pydantic-ai-harness emits no start or end marker of its own, and the
    events are in shared vocabulary with the native backend, so they cannot
    just be dropped for this one. Wrapping the delegate tool is where both
    boundaries are observable.

    A soft degradation (the harness returning a steering message for an
    exhausted delegate budget rather than raising) reads as a completed
    delegation, since it is indistinguishable from a normal reply here.
    """

    def __init__(
        self,
        dispatcher: EventDispatcher,
        state: AgentState,
        descriptions: Mapping[str, str],
        *,
        tool_name: str,
    ) -> None:
        """Bind the capability to one agent's dispatcher and state.

        Args:
            dispatcher: Dispatcher the lifecycle events are emitted through.
            state: Per-agent accounting, read for the current turn number.
            descriptions: Subagent descriptions, keyed by delegate name.
            tool_name: Name of the delegation tool to wrap.
        """
        self._dispatcher = dispatcher
        self._state = state
        self._descriptions = descriptions
        self._tool_name = tool_name

    @override
    async def wrap_tool_execute(
        self,
        ctx: RunContext[None],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        handler: WrapToolExecuteHandler,
    ) -> Any:
        if tool_def.name != self._tool_name:
            return await handler(args)
        task_id = str(args.get("agent_name") or self._tool_name)
        self._dispatcher.emit(
            SubagentStarted(
                task_id=task_id,
                description=self._descriptions.get(task_id, ""),
            ),
            turn=self._state.turn_count,
        )
        status = "completed"
        summary = ""
        try:
            result = await handler(args)
        except (KeyboardInterrupt, asyncio.CancelledError):
            # BaseException, so not caught below; an interrupted run still needs
            # its closing event.
            status = "stopped"
            summary = "cancelled"
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            status = "failed"
            summary = str(exc)
            raise
        else:
            summary = str(result)
            return result
        finally:
            self._dispatcher.emit(
                SubagentEnded(status=status, task_id=task_id, summary=summary[:200]),
                turn=self._state.turn_count,
            )


@cache
def openai_keyless_client(
    workload_identity: Callable[[], WorkloadIdentity],
) -> AsyncOpenAI:
    """Process-wide AsyncOpenAI for keyless (WIF) auth.

    The SDK only activates workload identity via a constructor argument, never
    from env vars, so every keyless build site injects this client. Cached so
    all agents share the SDK's WIF token cache (one federation exchange per
    ~hour) and one connection pool.

    Args:
        workload_identity: The host-supplied identity factory. It is the whole
            cache key: the rest of the host's auth is Codex's and names no
            other identity.
    """
    return AsyncOpenAI(workload_identity=workload_identity())


@cache
def openai_supports_stored_chaining(
    model_name: str, workload_identity: Callable[[], WorkloadIdentity] | None
) -> bool:
    """Whether ``previous_response_id`` chaining works for this OpenAI endpoint.

    With ``openai_previous_response_id='auto'``, pydantic-ai picks the prior
    response_id out of ``message_history`` and *trims* the request to only
    the new user turn — the original prompt is NOT re-sent, so the model
    has to recover the nonce from server-side state. ZDR projects silently
    treat ``store=true`` as ``store=false``, so the chain breaks: either the
    second request errors (response not found) or the model has no context
    for the nonce. Either way the probe returns False.

    Uses ``Agent.run_sync`` — call before entering the event loop (see
    ``warm_openai_probe``).

    Args:
        model_name: OpenAI model to probe.
        workload_identity: Host-supplied keyless identity factory, or None
            for an API key. Positional so every caller shares one cache entry.
    """
    nonce = uuid.uuid4().hex
    # Keyless runs must inject the WIF client here too, or the probe dies on
    # missing credentials and silently downgrades every run to stateless.
    model: str | OpenAIResponsesModel = f"openai-responses:{model_name}"
    if workload_identity is not None:
        model = OpenAIResponsesModel(
            model_name,
            provider=OpenAIProvider(
                openai_client=openai_keyless_client(workload_identity)
            ),
        )
    try:
        agent: Agent[None, str] = Agent(
            model,
            output_type=str,
            model_settings=OpenAIResponsesModelSettings(
                openai_store=True,
                openai_previous_response_id="auto",
            ),
        )
        first = agent.run_sync(f"Remember this nonce, reply OK: {nonce}")
        second = agent.run_sync(
            "Reply with only the nonce you were asked to remember.",
            message_history=first.all_messages(),
        )
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.info(
            "OpenAI stored chaining: unsupported (probe failed: %s); using stateless",
            exc,
        )
        return False
    supported = nonce in str(second.output)
    logger.info(
        "OpenAI stored chaining: %s",
        "supported" if supported else "unsupported (ZDR); using stateless",
    )
    return supported


def warm_openai_probe(model: ModelConfig) -> None:
    """Pre-run the stored-chaining probe so async build paths hit @cache.

    For a host about to run the pydantic-ai backend: the native backend
    manages its own server-side thread state and never consults the probe.
    No-op unless the model is on the OpenAI Responses provider. Must be called
    before entering the main event loop; ``Agent.run_sync`` can't be invoked
    from inside one.

    Args:
        model: The model the agents will run on.
    """
    if model.provider == "openai-responses":
        openai_supports_stored_chaining(model.name, model.workload_identity)
