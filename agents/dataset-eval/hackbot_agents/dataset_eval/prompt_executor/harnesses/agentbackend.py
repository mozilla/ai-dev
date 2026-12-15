# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""agentbackend, a library under test rather than a stock tool.

One harness per engine: the Claude Agent SDK and the Codex SDK as agentbackend
configures them, and its own pydantic-ai loop and tools.
"""

import contextlib
import os
from pathlib import Path

from agentbackend import Agent, AgentError, Backend, TurnContext, TurnDecision
from agentbackend.events import Text, Thinking, ToolCall, ToolResult
from agentbackend.model import ModelConfig
from agentbackend.options import AgentOptions
from agentbackend.usage import TokenUsage
from claude_agent_sdk import (
    AssistantMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from hackbot_runtime.claude import Reporter
from pydantic import BaseModel, Field
from weave.conversation import start_conversation
from weave.conversation.agent_context import resolve_agent_name

from . import UNATTENDED, Looping, Run, harness_env, record, record_usage, trace

# agentbackend's provider ids to the vendors whose credentials a run keeps.
_VENDORS = {"openai-responses": "openai"}


class Final(BaseModel):
    message: str = Field(description="Your final message, stating the outcome.")


def to_messages(event, model: str) -> list:
    """An agentbackend event as the claude-agent-sdk messages it corresponds to."""
    if isinstance(event, Text):
        return [AssistantMessage([TextBlock(event.text)], model)]
    if isinstance(event, Thinking):
        return [AssistantMessage([ThinkingBlock(event.text, "")], model)]
    if isinstance(event, ToolCall):
        block = ToolUseBlock(event.id or "", event.name or "", event.input or {})
        return [AssistantMessage([block], model)]
    if isinstance(event, ToolResult):
        block = ToolResultBlock(event.id or "", event.output or "", event.is_error)
        return [UserMessage([block])]
    return []


def usage_of(usage: TokenUsage) -> dict[str, int]:
    """Agentbackend's usage, whose input count includes the cache's, in dataset-eval's shape."""
    return {
        "input_tokens": usage.input_tokens
        - usage.cache_read_tokens
        - usage.cache_write_tokens,
        "output_tokens": usage.output_tokens,
        "cache_read_input_tokens": usage.cache_read_tokens,
        "cache_creation_input_tokens": usage.cache_write_tokens,
    }


class _Recorder:
    """A turn hook that records each turn and stops a run that loops."""

    def __init__(self, run: Run, model: str, reporter: Reporter, traced, provider):
        self.run, self.model, self.reporter = run, model, reporter
        self.traced, self.provider = traced, provider
        self.looping: Looping | None = None

    async def __call__(self, ctx: TurnContext) -> TurnDecision | None:
        messages = [m for e in ctx.events for m in to_messages(e, self.model)]
        if self.traced is not None:
            trace(self.traced, messages, self.provider, model=self.model)
        for msg in messages:
            self.reporter.message(msg)
            try:
                record(self.run, msg)
            except Looping as e:
                self.looping = e
                return TurnDecision("stop")
        return None


class AgentBackend:
    def __init__(self, name: str, backend: Backend, provider: str | None = None):
        self.name, self.backend = name, backend
        # The native engines take the model as their stock harness does.
        self.provider = provider
        self.vendor = _VENDORS.get(provider, provider) if provider else None

    async def run(
        self, prompt: str, tree: Path, model: str, effort: str | None, run: Run
    ) -> None:
        config = ModelConfig.resolve(
            f"{self.provider}:{model}" if self.provider else model, effort
        )
        vendor = _VENDORS.get(config.provider, config.provider)
        own = harness_env(vendor)
        for key in set(os.environ) - set(own):
            del os.environ[key]
        codex_key = os.environ.get("CODEX_API_KEY")
        if vendor == "openai" and codex_key and "OPENAI_API_KEY" not in os.environ:
            os.environ["OPENAI_API_KEY"] = codex_key
        # Weave traces the Claude Agent SDK itself; the other engines are traced here.
        traced_here = (
            self.backend is Backend.PYDANTIC_AI or config.provider != "anthropic"
        )
        with (
            Reporter(verbose=True, log_path=None) as reporter,
            self._conversation(traced_here, prompt, model) as traced,
        ):
            reporter.header(f"{self.name} {model}")
            recorder = _Recorder(run, model, reporter, traced, vendor)
            agent = Agent(
                AgentOptions(
                    backend=self.backend,
                    system_prompt=UNATTENDED,
                    output_model=Final,
                    model=config,
                    cwd=tree,
                    turn_hooks=[recorder],
                )
            )
            result = None
            try:
                result = await agent.run(prompt)
            except AgentError as e:
                run.error = str(e)
            finally:
                agent.close()
                usage = usage_of(agent.state.usage)
                if any(usage.values()):
                    run.usage = {config.name: usage}
                run.cost_usd = agent.state.total_cost_usd or None
                if traced is not None and self.backend is Backend.NATIVE and run.usage:
                    record_usage(traced, usage, config.name, vendor)
            if result is not None:
                run.message = result.message
            if recorder.looping:
                raise recorder.looping

    @contextlib.contextmanager
    def _conversation(self, traced: bool, prompt: str, model: str):
        if not traced:
            yield None
            return
        conversation = start_conversation(
            agent_name=resolve_agent_name(self.name), model=model
        )
        with (
            conversation,
            conversation.start_turn(
                user_message=prompt, system_instructions=[UNATTENDED]
            ) as turn,
        ):
            yield turn


HARNESSES = (
    AgentBackend("agentbackend_claude_code", Backend.NATIVE, "anthropic"),
    AgentBackend("agentbackend_codex", Backend.NATIVE, "openai"),
    AgentBackend("agentbackend_pydantic_ai", Backend.PYDANTIC_AI),
)
