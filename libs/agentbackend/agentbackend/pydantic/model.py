"""Model configuration for pydantic-ai agents."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Literal, cast

from anthropic import AsyncAnthropic
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.together import TogetherProvider

from ..auth import anthropic_oauth_configured, anthropic_wif_configured
from .capabilities import openai_keyless_client, openai_supports_stored_chaining

if TYPE_CHECKING:
    from anthropic.types.beta import BetaThinkingConfigParam
    from openai.types.shared import ReasoningEffort
    from pydantic_ai import ModelSettings
    from pydantic_ai.models.anthropic import AnthropicModelSettings
    from pydantic_ai.models.openai import OpenAIResponsesModelSettings
    from pydantic_ai.profiles.openai import OpenAIModelProfile

    from ..auth import OpenAIWorkloadIdentityAuth
    from ..model import ModelConfig

_AnthropicEffortLevel = Literal["low", "medium", "high", "xhigh", "max"]
TOGETHER_DEEPSEEK_V4_FLASH_MODEL = "deepseek-ai/deepseek-v4-flash-0731"


@dataclass(frozen=True)
class PydanticAIModelConfig:
    """Pydantic AI model configuration."""

    model: ModelConfig
    settings: ModelSettings | None

    @classmethod
    def from_config(cls, model: ModelConfig) -> PydanticAIModelConfig:
        """Build a pydantic-ai model config.

        Args:
            model: Resolved model identity to elaborate.
        """
        return cls(
            model=model,
            settings=build_model_settings(
                model.provider,
                model.raw_effort,
                model_name=model.name,
                uses_1m_context=model.uses_1m_context,
                uses_oauth=anthropic_oauth_configured(),
                auth=model.auth,
            ),
        )

    def agent_model(
        self,
    ) -> str | AnthropicModel | OpenAIChatModel | OpenAIResponsesModel:
        """Build the model argument for ``pydantic_ai.Agent``.

        Most providers use the ``provider:model`` spec. Providers that need
        custom authentication or capability overrides receive an injected model.

        ``AnthropicProvider`` raises if ``ANTHROPIC_API_KEY`` is absent, so every
        keyless path (``ANTHROPIC_AUTH_TOKEN``, WIF env vars, or an ``ant auth
        login`` profile) injects an explicit client and lets the SDK's credential
        chain pick the source and own token lifetime (expired profile tokens are
        refreshed via the refresh_token grant and written back; a mid-run 401
        forces a refresh). The chain's precedence differs from ours in one case:
        an explicitly selected profile outranks WIF env vars when both are
        present. ``ANTHROPIC_API_KEY`` falls through to the spec string and is
        handled natively by pydantic-ai.

        OpenAI WIF likewise needs an injected ``AsyncOpenAI`` — the SDK only
        activates workload identity via a constructor argument, never from env
        vars, so the host supplies the identity as the model's ``auth``.
        ``OPENAI_API_KEY`` falls through to the spec string.
        """
        if self.model.provider == "anthropic" and (
            anthropic_oauth_configured() or anthropic_wif_configured()
        ):
            return AnthropicModel(
                self.model.name,
                provider=AnthropicProvider(anthropic_client=self._keyless_client()),
            )
        if (
            self.model.provider == "together"
            and self.model.name.lower() == TOGETHER_DEEPSEEK_V4_FLASH_MODEL
        ):
            provider = TogetherProvider()
            # Together-hosted V4 Flash produces malformed tool output when
            # pydantic-ai forces tool_choice="required". Keep tool use in
            # auto mode. Remove this override once pydantic-ai#7406 is fixed.
            profile = cast(
                "OpenAIModelProfile", provider.model_profile(self.model.name) or {}
            )
            profile["openai_supports_tool_choice_required"] = False
            return OpenAIChatModel(
                self.model.name,
                provider=provider,
                profile=profile,
            )
        if self.model.provider == "openai-responses" and self.model.auth is not None:
            return OpenAIResponsesModel(
                self.model.name,
                provider=OpenAIProvider(
                    openai_client=openai_keyless_client(
                        self.model.auth.workload_identity
                    )
                ),
            )
        return self.model.spec

    @staticmethod
    @cache
    def _keyless_client() -> AsyncAnthropic:
        """Process-wide AsyncAnthropic for keyless (bearer/WIF/profile) auth.

        Cached so all agents share the SDK's token cache (one federation
        exchange or refresh grant per expiry) and one connection pool; sharing
        also keeps concurrent agents from racing the profile refresh-token
        rotation. The client carries no per-request/conversation state and
        pydantic-ai never closes an injected client, so the sharing is safe.
        A static ``ANTHROPIC_AUTH_TOKEN`` is captured at first construction and
        never re-read; profile/WIF credentials are re-sourced per exchange.
        """
        return AsyncAnthropic()


def build_model_settings(
    provider: str,
    effort: str | None,
    *,
    model_name: str | None = None,
    uses_1m_context: bool = False,
    uses_oauth: bool = False,
    auth: OpenAIWorkloadIdentityAuth | None = None,
) -> ModelSettings | None:
    """Translate neutral ``effort`` and 1M-context flag to provider settings.

    ``auth`` is the model's host-supplied OpenAI credentials, which the
    stored-chaining probe needs to reach a keyless endpoint.
    """
    if provider == "anthropic":
        # Headroom for adaptive thinking + tool/text response. Anthropic's
        # provider default is too low and trips the budget before any
        # output is emitted.
        anthropic_kwargs: AnthropicModelSettings = {
            "max_tokens": 64000,
            # Match Claude SDK caching: place breakpoints on tools, system
            # prompt, and the trailing message so multi-turn runs hit cache.
            "anthropic_cache": True,
            "anthropic_cache_tool_definitions": True,
            "anthropic_cache_instructions": True,
        }
        if effort:
            # Anthropic accepts the same effort names plus "xhigh"; "max" is
            # a stricter tier than OpenAI's "xhigh", so cross-provider "max"
            # is not a strict synonym.
            anthropic_kwargs["anthropic_effort"] = cast("_AnthropicEffortLevel", effort)
            # Effort alone tunes the budget; ``anthropic_thinking`` is what
            # actually enables reasoning blocks on the response.
            thinking: dict[str, object] = {"type": "adaptive"}
            # Opus 4.7+ omits thinking blocks by default; ask for the same
            # summary that Claude Code surfaces. Sonnet ignores ``display``
            # and keeps emitting raw thinking either way.
            if model_name and "opus" in model_name.lower():
                thinking["display"] = "summarized"
            anthropic_kwargs["anthropic_thinking"] = cast(
                "BetaThinkingConfigParam", thinking
            )
        beta_flags: list[str] = []
        if uses_1m_context:
            beta_flags.append("context-1m-2025-08-07")
        if uses_oauth:
            beta_flags.append("oauth-2025-04-20")
        if beta_flags:
            anthropic_kwargs["extra_headers"] = {
                "anthropic-beta": ",".join(beta_flags),
            }
        return anthropic_kwargs
    if provider == "openai-responses":
        # Opt in to reasoning summaries so logs surface readable
        # ``thinking:`` text instead of ``[redacted N bytes]`` for the
        # encrypted reasoning blocks. OpenAI may still omit a summary on
        # unverified orgs / certain models, in which case the redacted
        # fallback still applies.
        openai_kwargs: OpenAIResponsesModelSettings = {
            "openai_reasoning_summary": "detailed",
        }
        # The GPT-5.6 family accepts reasoning effort "max" as a real tier
        # above "xhigh" (developers.openai.com/api/docs/models/gpt-5.6-luna),
        # and the SDK's ReasoningEffort literal includes it. The cast only
        # narrows the neutral ``str``, which the host has already validated
        # per provider.
        if effort:
            openai_kwargs["openai_reasoning_effort"] = cast("ReasoningEffort", effort)
        if model_name:
            # ZDR projects silently no-op ``store=true``; fall back to
            # full-history replay there.
            if openai_supports_stored_chaining(
                model_name, auth.workload_identity if auth else None
            ):
                openai_kwargs["openai_store"] = True
                openai_kwargs["openai_previous_response_id"] = "auto"
            else:
                openai_kwargs["openai_store"] = False
        return openai_kwargs
    if provider == "together" and effort:
        # Together's OpenAI-compatible API accepts reasoning_effort (verified
        # against zai-org/GLM-5.2: low/high/xhigh all accepted); without this
        # the four effort tiers silently collapse into the model default.
        # "max" is not in the accepted set — map it to the top tier.
        return cast(
            "ModelSettings",
            {"openai_reasoning_effort": "xhigh" if effort == "max" else effort},
        )
    return None
