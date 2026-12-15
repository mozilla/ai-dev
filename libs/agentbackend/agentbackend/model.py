"""Model configuration shared by all backends."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from openai.auth import WorkloadIdentity

    from .auth import OpenAIWorkloadIdentityAuth

# Canonical provider ids, in pydantic-ai's spelling: OpenAI's Responses
# endpoint is ``openai-responses`` there.
PROVIDERS = frozenset({"anthropic", "openai-responses", "together"})

# User-facing provider names, mapped to the canonical id.
PROVIDER_ALIASES: Mapping[str, str] = MappingProxyType({"openai": "openai-responses"})

_DISPLAY_ALIASES: Mapping[str, str] = MappingProxyType(
    {v: k for k, v in PROVIDER_ALIASES.items()}
)

_CONTEXT_1M_MARKER = "[1m]"


@dataclass(frozen=True)
class ModelConfig:
    """Fully resolved model: provider, model name, effort, 1M-context, and auth."""

    provider: str
    """Canonical provider id (anthropic, openai-responses, etc)."""

    name: str
    """Model name."""

    uses_1m_context: bool
    """Whether the 1M-context beta is requested."""

    raw_effort: str | None
    """Effort tier for this model."""

    auth: OpenAIWorkloadIdentityAuth | None = None
    """Credentials the host supplies for the provider.

    None leaves the provider's SDK to find its own, from an API key or the
    keyless credentials ``agentbackend.auth`` detects in the environment.
    """

    @classmethod
    def resolve(
        cls,
        spec: str,
        effort: str | None = None,
        *,
        auth: OpenAIWorkloadIdentityAuth | None = None,
    ) -> ModelConfig:
        """Build a ModelConfig from a model spec and effort tier.

        Args:
            spec: ``<provider>:<model_name>``, optionally ending in ``[1m]``.
            effort: Effort tier; None keeps the provider's default.
            auth: Host-supplied credentials for the provider, if any.

        Raises:
            ValueError: The spec is malformed or names an unknown provider.

        Example:
            ModelConfig.resolve("anthropic:claude-opus-4-6[1m]", "high")
        """
        provider, raw_name = parse_model_spec(spec)
        name, uses_1m = split_context_marker(raw_name)
        return cls(
            provider=provider,
            name=name,
            uses_1m_context=uses_1m,
            raw_effort=effort,
            auth=auth,
        )

    @property
    def workload_identity(self) -> Callable[[], WorkloadIdentity] | None:
        """The host-supplied OpenAI identity factory, or None without host auth."""
        return self.auth.workload_identity if self.auth else None

    @property
    def spec(self) -> str:
        """Canonical ``provider:model`` form (no ``[1m]`` marker)."""
        return f"{self.provider}:{self.name}"

    @property
    def display_spec(self) -> str:
        """User-facing spec for log lines (provider alias + ``[1m]`` marker)."""
        base = display_model_spec(self.spec)
        return f"{base}{_CONTEXT_1M_MARKER}" if self.uses_1m_context else base


def parse_model_spec(spec: str) -> tuple[str, str]:
    """Split ``<provider>:<model_name>`` into ``(canonical_provider, model_name)``.

    Accepts the user-facing provider names (``openai``) as well as the
    canonical ones, so a canonical spec parses to itself. The model name is
    returned as written, ``[1m]`` marker included.

    Raises:
        ValueError: The spec is malformed or names an unknown provider.
    """
    raw = spec.strip()
    provider, sep, name = raw.partition(":")
    if not sep or not provider or not name:
        raise ValueError(
            f"model spec {raw!r} must have the form '<provider>:<model_name>'"
            " (e.g. 'anthropic:claude-opus-4-6')"
        )
    canonical = PROVIDER_ALIASES.get(provider, provider)
    if canonical not in PROVIDERS:
        valid = sorted(_DISPLAY_ALIASES.get(known, known) for known in PROVIDERS)
        raise ValueError(
            f"model provider {provider!r} not recognised."
            f" Valid providers: {', '.join(valid)}"
        )
    return canonical, name


def split_context_marker(name: str) -> tuple[str, bool]:
    """Strip the ``[1m]`` 1M-context marker; report whether it was present."""
    return name.removesuffix(_CONTEXT_1M_MARKER), name.endswith(_CONTEXT_1M_MARKER)


def display_model_spec(spec: str) -> str:
    """Return *spec* with the user-facing provider name (e.g. ``openai``)."""
    provider, _, name = spec.partition(":")
    return f"{_DISPLAY_ALIASES.get(provider, provider)}:{name}" if name else spec
