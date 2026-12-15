"""Provider credentials: what the backends detect, and what a host supplies.

Anthropic's keyless credentials are announced by the SDK's own environment
variables and profile files, so the backends detect them here. OpenAI's
workload identity is activated only by a constructor argument, and how the
identity is sourced is a deployment matter, so a host hands it in as an
``OpenAIWorkloadIdentityAuth`` on the model it resolves.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from openai.auth import WorkloadIdentity

# Anthropic auth/federation env vars. The Codex (openai) runtime inherits the
# whole process environment, and its built-in Anthropic provider activates OIDC
# federation from these — failing with "oidc_federation config requires an
# identity token" when none is present. The codex engine suppresses them so an
# openai run never trips anthropic auth that belongs to a different provider.
ANTHROPIC_AUTH_ENV_VARS: frozenset[str] = frozenset(
    {
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_FEDERATION_RULE_ID",
        "ANTHROPIC_ORGANIZATION_ID",
        "ANTHROPIC_SERVICE_ACCOUNT_ID",
        "ANTHROPIC_WORKSPACE_ID",
        "ANTHROPIC_IDENTITY_TOKEN",
        "ANTHROPIC_IDENTITY_TOKEN_FILE",
    }
)


@dataclass(frozen=True)
class OpenAIWorkloadIdentityAuth:
    """Keyless OpenAI auth through Workload Identity Federation.

    Each backend consumes the identity its own way: the pydantic-ai backend
    builds its OpenAI client from ``workload_identity``, and the Codex runtime,
    which has no federation support, runs ``token_command`` for a bearer.
    Both must resolve to the same identity.
    """

    workload_identity: Callable[[], WorkloadIdentity]
    """Builds the SDK workload-identity mapping; called once per process.

    Must be hashable, and the same callable every time (a module-level
    function, say) rather than a closure built per model: the pydantic-ai
    backend keeps one client and one stored-chaining probe result per factory.
    """

    token_command: tuple[str, ...]
    """Command and arguments that print a bearer for that identity on stdout.

    Codex runs it at startup, on a refresh interval, and again after a 401.
    """

    provider_id: str = "openai-workload-identity"
    """Id of the Codex model provider the bearer is attached to."""

    def __post_init__(self) -> None:
        try:
            hash(self.workload_identity)
        except TypeError as exc:
            raise TypeError(
                "OpenAIWorkloadIdentityAuth.workload_identity must be hashable"
            ) from exc


def _anthropic_config_dir() -> Path | None:
    """Resolve the Anthropic config directory exactly as the anthropic SDK does.

    Priority: ``ANTHROPIC_CONFIG_DIR`` → ``%APPDATA%/Anthropic`` (Windows) →
    ``HOME/.config/anthropic``.  This predicts which profile the SDK's
    credential chain will load (the SDK ignores ``XDG_CONFIG_HOME``), so any
    divergence would gate auth on a profile the injected client never reads.
    """
    override = os.environ.get("ANTHROPIC_CONFIG_DIR", "").strip()
    if override:
        return Path(override)
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "Anthropic"
    home = os.environ.get("HOME", "").strip()
    if home:
        return Path(home) / ".config" / "anthropic"
    return None


def _profile_oauth_usable() -> bool:
    """True when the Anthropic CLI profile can supply an OAuth bearer token.

    Profile selection follows the Anthropic CLI: ``ANTHROPIC_PROFILE`` env var,
    else the ``active_config`` file, else ``default``. Reads
    ``configs/<profile>.json`` → ``credentials/<profile>.json`` (or the path
    from ``credentials_path``). Mirrors the SDK's user_oauth provider: a
    profile with a ``client_id`` requires a stored ``refresh_token`` (the SDK
    errors without one) and is then usable regardless of expiry — the SDK runs
    the refresh_token grant itself, rotating and persisting the tokens.
    Without a ``client_id`` the credentials are externally rotated and only a
    non-expired ``access_token`` is usable.
    """
    config_dir = _anthropic_config_dir()
    if config_dir is None:
        return False
    profile = os.environ.get("ANTHROPIC_PROFILE", "").strip()
    if not profile:
        try:
            profile = (config_dir / "active_config").read_text(
                encoding="utf-8"
            ).strip() or "default"
        except OSError:
            profile = "default"
    profile_file = config_dir / "configs" / f"{profile}.json"
    try:
        profile_data = json.loads(profile_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    auth = profile_data.get("authentication", {})
    if auth.get("type") != "user_oauth":
        return False
    creds_path_override = auth.get("credentials_path")
    creds_path = (
        Path(creds_path_override)
        if creds_path_override
        else config_dir / "credentials" / f"{profile}.json"
    )
    try:
        creds = json.loads(creds_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not creds.get("access_token"):
        return False
    # The SDK int()-coerces expires_at and rejects malformed values on every
    # call, refreshable or not.
    expires_at = creds.get("expires_at")
    if expires_at is not None:
        try:
            expires_at = int(expires_at)
        except (TypeError, ValueError):
            return False
    if auth.get("client_id"):
        return bool(creds.get("refresh_token"))
    return expires_at is None or time.time() < expires_at


def anthropic_wif_configured() -> bool:
    """True when WIF should supply Anthropic auth: federation rule + org set, no API
    key, and no ``ANTHROPIC_AUTH_TOKEN`` (bearer token takes precedence over WIF)."""
    if os.environ.get("ANTHROPIC_API_KEY") is not None:
        return False
    if os.environ.get("ANTHROPIC_AUTH_TOKEN") is not None:
        return False
    return bool(
        os.environ.get("ANTHROPIC_FEDERATION_RULE_ID")
        and os.environ.get("ANTHROPIC_ORGANIZATION_ID")
    )


def anthropic_oauth_configured() -> bool:
    """True when an OAuth bearer token is available as the active Anthropic credential.

    Checks ``ANTHROPIC_AUTH_TOKEN`` first, then falls back to the selected
    profile in the Anthropic config directory (a usable profile includes an
    expired token the SDK can refresh).  ``ANTHROPIC_API_KEY``, if present,
    takes SDK precedence so OAuth mode is inactive in that case.
    """
    if os.environ.get("ANTHROPIC_API_KEY") is not None:
        return False
    if os.environ.get("ANTHROPIC_AUTH_TOKEN") is not None:
        return True
    return _profile_oauth_usable()
