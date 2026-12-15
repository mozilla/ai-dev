"""Transformers for ``AgentOptions`` to Codex SDK config, thread, and turn kwargs."""

from __future__ import annotations

import json
import logging
import os
import re
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from openai_codex import ApprovalMode, CodexConfig, Sandbox
from openai_codex.generated.v2_all import ReasoningEffort

from ..options import McpStdioServer

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ..auth import OpenAIWorkloadIdentityAuth
    from ..options import AgentOptions

logger = logging.getLogger(__name__)

_CONFIG_KEY_PART_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# Custom Codex provider used for keyless (WIF) runs. Codex has no WIF support of
# its own, but a provider may take its bearer from a command: Codex runs the
# command, caches the token, re-runs it every refresh_interval_ms, and again
# after a 401 -- so a multi-hour run survives ~1h federated tokens.
_WIF_BASE_URL = "https://api.openai.com/v1"
# Codex's own default; the exchanged token outlives it by a wide margin.
_WIF_REFRESH_INTERVAL_MS = 300_000
# Well above Codex's 5s default: the command makes two network round trips
# (subject token from the metadata service, then the auth.openai.com exchange).
_WIF_TIMEOUT_MS = 30_000

# Codex groups a server's tools under this prefix plus the server name, with
# anything outside [A-Za-z0-9_] in the name replaced by an underscore.
_MCP_NAMESPACE_PREFIX = "mcp__"

# Codex offers only two approval modes; ``deny_all`` blocks unattended turns,
# so ``auto_review`` is the only viable choice. Paired with the
# default unrestricted sandbox mirrors the native anthropic engine's
# ``permission_mode="bypassPermissions"`` for trusted research VMs.
_APPROVAL_MODE = ApprovalMode.auto_review
_DEFAULT_SANDBOX = Sandbox.full_access
_RESTRICTED_SANDBOX = Sandbox.read_only

# The extraction turn only formats an already-reached conclusion as JSON, so it
# runs at a low reasoning tier to keep its cost negligible.
_EXTRACT_EFFORT = ReasoningEffort.low

# The GPT-5.6 family accepts reasoning effort "max" as a real tier above
# "xhigh" (developers.openai.com/api/docs/models/gpt-5.6-luna). The codex
# SDK's enum doesn't declare the member yet, but its _missing_ hook mints
# forward-compatible members for unknown tiers, so "max" passes through
# verbatim instead of being downgraded.
_EFFORT_BY_NAME: dict[str, ReasoningEffort] = {
    "none": ReasoningEffort.none,
    "low": ReasoningEffort.low,
    "medium": ReasoningEffort.medium,
    "high": ReasoningEffort.high,
    "xhigh": ReasoningEffort.xhigh,
    "max": ReasoningEffort("max"),
}
# Keys whose value is one subschema, a list of subschemas, or a name->subschema
# map. The strictifier only recurses through these, so property *names* that
# collide with schema keywords (a field called "default") are never touched.
_SUBSCHEMA_KEYS = ("items", "additionalProperties", "contains", "propertyNames")
_SUBSCHEMA_LIST_KEYS = ("anyOf", "oneOf", "allOf", "prefixItems")
_SUBSCHEMA_MAP_KEYS = ("properties", "patternProperties", "$defs")


def build_codex_config(
    options: AgentOptions[Any], *, ephemeral_auth: bool = False
) -> CodexConfig:
    """Build the Codex runtime configuration for the agent.

    The Codex runtime takes MCP servers as ``-c`` config overrides rather than a
    config file, so the neutral server mappings are flattened to
    ``mcp_servers.<name>.<key>=<value>`` strings. Web search is always disabled
    for parity with the other backends.

    Args:
        options: Neutral options for a single agent run.
        ephemeral_auth: Keep this process's API-key login in memory.
    """
    overrides = [
        # Match the other backends, which do not expose a web-search tool.
        _config_override("web_search", value="disabled"),
    ]
    if ephemeral_auth:
        overrides.append(
            _config_override("cli_auth_credentials_store", value="ephemeral")
        )
    if options.allowed_tools is not None:
        if options.allowed_tools:
            raise NotImplementedError(
                "CodexAgent does not support a specific allowed_tools allowlist"
            )
        # An empty allowlist removes Codex's command-execution tool. The
        # read-only sandbox selected by build_thread_kwargs also prevents the
        # remaining file-change surface from mutating the workspace.
        overrides.append(_config_override("features", "shell_tool", value=False))
    overrides.extend(_mcp_config_overrides(options.mcp_servers))
    if options.model.auth is not None:
        overrides.extend(_wif_provider_overrides(options.model.auth))
    env = dict(options.env)
    return CodexConfig(config_overrides=tuple(overrides), env=env or None)


def build_thread_kwargs(options: AgentOptions[Any]) -> dict[str, Any]:
    """Build kwargs for ``thread_start`` / ``thread_resume`` / ``thread_fork``.

    Args:
        options: Neutral options for a single agent run.
    """
    extra = dict(options.harness_extra_options)
    sandbox_value = extra.pop("sandbox", None)
    if extra:
        raise ValueError(f"unknown codex harness options: {sorted(extra)}")
    # An explicit sandbox overrides only the allowlist-DERIVED sandbox below;
    # it does not restore tools the allowlist removed. allowed_tools=() with
    # {"sandbox": "full-access"} yields a full-access sandbox whose shell
    # tool is still disabled by build_codex_config — the two options compose,
    # they don't conflict-resolve.
    if sandbox_value is not None:
        sandbox = Sandbox(str(sandbox_value))
    elif options.allowed_tools is not None and not options.allowed_tools:
        sandbox = _RESTRICTED_SANDBOX
    else:
        sandbox = _DEFAULT_SANDBOX
    kwargs: dict[str, Any] = {
        "model": options.model.name,
        "developer_instructions": options.system_prompt,
        "approval_mode": _APPROVAL_MODE,
        "sandbox": sandbox,
    }
    if options.cwd is not None:
        kwargs["cwd"] = str(options.cwd)
    return kwargs


def build_explore_turn_kwargs(options: AgentOptions[Any]) -> dict[str, Any]:
    """Build kwargs for the exploration turn (effort only, no schema).

    The exploration turn deliberately omits ``output_schema`` so the model can
    reason and narrate freely. Codex's ``output_schema`` constrains *every*
    agent message in a turn (a Responses-endpoint limitation, openai/codex#19816),
    so it is applied only on the separate extraction turn instead.

    Args:
        options: Neutral options for a single agent run.
    """
    kwargs: dict[str, Any] = {}
    effort = _resolve_effort(options.model.raw_effort)
    if effort is not None:
        kwargs["effort"] = effort
    return kwargs


def build_extract_turn_kwargs(options: AgentOptions[Any]) -> dict[str, Any]:
    """Build kwargs for the extraction turn (structured-output schema, low effort).

    Runs after exploration on the same thread to format the conclusion as schema
    JSON. It does no tool work, so the openai/codex#19816 schema-constrains-every-
    message limitation is moot — there are no intermediate messages to pollute.

    Args:
        options: Neutral options for a single agent run.
    """
    return {
        "output_schema": _strict_schema(options.output_model.model_json_schema()),
        "effort": _EXTRACT_EFFORT,
    }


def _resolve_effort(raw_effort: str | None) -> ReasoningEffort | None:
    if raw_effort is None:
        return None
    try:
        return _EFFORT_BY_NAME[raw_effort]
    except KeyError as exc:
        raise ValueError(f"unsupported Codex effort {raw_effort!r}") from exc


def _stdio_server_config(server: McpStdioServer) -> dict[str, Any]:
    """Map a neutral stdio server to Codex's ``mcp_servers`` table keys.

    Codex starts a stdio server with a cleared environment holding only a core
    whitelist (``WINDOWS_CORE_ENV_VARS`` / ``DEFAULT_ENV_VARS`` in codex-rs),
    where the other harnesses hand it the whole parent environment. Inherited
    variables are therefore forwarded by name through ``env_vars``, every
    parent variable when the server asks for the whole environment; Codex
    resolves the values from its own environment when it starts the server.

    Args:
        server: The neutral server description.
    """
    inherited = (
        sorted(os.environ) if server.inherit_env is None else list(server.inherit_env)
    )
    return {
        "command": server.command,
        "args": list(server.args),
        "env": dict(server.env),
        "env_vars": inherited,
        "tool_timeout_sec": server.tool_timeout,
    }


def _mcp_tool_namespace(server_name: str) -> str:
    """Return the tool namespace Codex gives an MCP server's tools.

    Args:
        server_name: The server's key in the ``mcp_servers`` table.
    """
    return _MCP_NAMESPACE_PREFIX + server_name.replace("-", "_")


def _mcp_config_overrides(servers: Mapping[str, object]) -> list[str]:
    """Flatten MCP servers to overrides and make their tools direct calls.

    On a model that runs in Code Mode, Codex offers MCP tools only from inside
    an ``exec`` cell. A cell still running after its yield time hands control
    back, and the model resumes it with ``wait``, which yields again every ten
    seconds by default. Each ``wait`` is a model request that re-reads the
    whole conversation, so a tool call that takes an hour costs hundreds of
    requests. Naming a server's namespace direct-only exposes its tools as
    ordinary function calls instead: the turn blocks until the call returns,
    as it does on the other backends.

    Args:
        servers: The ``AgentOptions.mcp_servers`` mapping.
    """
    overrides: list[str] = []
    namespaces: list[str] = []
    for name, raw in servers.items():
        _validate_config_key_part(name)
        if isinstance(raw, McpStdioServer):
            config = _stdio_server_config(raw)
        elif isinstance(raw, dict):
            config = raw
        else:
            config = _server_as_dict(raw)
            if not config:
                logger.warning("Skipping unsupported MCP server entry %s", name)
                continue
        namespaces.append(_mcp_tool_namespace(name))
        for key in ("command", "url", "tool_timeout_sec"):
            value = config.get(key)
            if value is not None:
                overrides.append(
                    _config_override("mcp_servers", name, key, value=value)
                )
        for key in ("args", "env_vars"):
            values = config.get(key)
            if values:
                overrides.append(
                    _config_override("mcp_servers", name, key, value=list(values))
                )
        env = config.get("env")
        if env:
            overrides.append(
                _config_override("mcp_servers", name, "env", value=dict(env))
            )
        for key in ("enabled_tools", "disabled_tools"):
            tools = config.get(key)
            if tools is not None:
                overrides.append(
                    _config_override("mcp_servers", name, key, value=list(tools))
                )
    if namespaces:
        overrides.append(
            _config_override(
                "features",
                "code_mode",
                "direct_only_tool_namespaces",
                value=namespaces,
            )
        )
    return overrides


def _wif_provider_overrides(auth: OpenAIWorkloadIdentityAuth) -> list[str]:
    """Overrides pointing Codex at a WIF-authenticated OpenAI provider.

    ``requires_openai_auth=false`` keeps Codex from prompting for a login or
    reading ``auth.json``; the bearer comes from the host's token command
    instead. Codex re-runs that command on every refresh, so a host should
    name an interpreter directly rather than a launcher that resolves an
    environment each time.

    Args:
        auth: The host-supplied identity: its provider id and token command.

    Raises:
        ValueError: The token command is empty.
    """
    if not auth.token_command:
        raise ValueError("OpenAI workload-identity auth needs a token command")
    command, *args = auth.token_command
    provider = ("model_providers", auth.provider_id)
    return [
        _config_override("model_provider", value=auth.provider_id),
        _config_override(*provider, "name", value="OpenAI via WIF"),
        _config_override(*provider, "base_url", value=_WIF_BASE_URL),
        _config_override(*provider, "wire_api", value="responses"),
        _config_override(*provider, "requires_openai_auth", value=False),
        _config_override(*provider, "auth", "command", value=command),
        _config_override(*provider, "auth", "args", value=args),
        _config_override(
            *provider, "auth", "refresh_interval_ms", value=_WIF_REFRESH_INTERVAL_MS
        ),
        _config_override(*provider, "auth", "timeout_ms", value=_WIF_TIMEOUT_MS),
    ]


def _server_as_dict(server: Any) -> dict[str, Any]:
    return {
        key: getattr(server, key)
        for key in (
            "command",
            "url",
            "args",
            "env",
            "env_vars",
            "tool_timeout_sec",
            "enabled_tools",
            "disabled_tools",
        )
        if getattr(server, key, None) is not None
    }


def _strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy adjusted for Codex's strict structured-output rules.

    Strict mode rejects schemas (``invalid_json_schema``) unless every object
    node forbids extra properties and lists *every* property key in
    ``required`` (pydantic omits fields that have defaults), ``$ref`` nodes
    carry no sibling keywords (pydantic adds ``description``), and ``default``
    annotations are absent. The model is thereby forced to emit defaulted
    fields explicitly, which the output model validates fine.

    Args:
        schema: A JSON Schema produced from the output model.

    Raises:
        ValueError: The schema holds a free-form mapping (a ``dict`` field),
            which strict mode cannot express.
    """
    copied = deepcopy(schema)
    _strictify(copied)
    return copied


def _strictify(node: Any) -> None:
    if not isinstance(node, dict):
        return
    if "$ref" in node:
        ref = node["$ref"]
        node.clear()
        node["$ref"] = ref
        return
    node.pop("default", None)
    if node.get("type") == "object":
        extra = node.setdefault("additionalProperties", False)
        if extra is not False:
            # A dict-typed field renders as an object whose additionalProperties
            # is a schema. Strict mode has no way to say "any keys", so the
            # request would be rejected at the extraction turn -- after the
            # whole exploration was paid for. Fail here instead.
            raise ValueError(
                "Codex strict output cannot express a free-form mapping"
                f" (additionalProperties={extra!r}); model it as a list of"
                " key/value objects"
            )
        properties = node.get("properties")
        if isinstance(properties, dict):
            node["required"] = list(properties)
    for key in _SUBSCHEMA_KEYS:
        _strictify(node.get(key))
    for key in _SUBSCHEMA_LIST_KEYS:
        for child in node.get(key) or ():
            _strictify(child)
    for key in _SUBSCHEMA_MAP_KEYS:
        child_map = node.get(key)
        if isinstance(child_map, dict):
            for child in child_map.values():
                _strictify(child)


def _config_override(*parts: str, value: Any) -> str:
    for part in parts:
        _validate_config_key_part(part)
    return f"{'.'.join(parts)}={_toml_literal(value)}"


def _validate_config_key_part(part: str) -> None:
    if not _CONFIG_KEY_PART_RE.fullmatch(part):
        raise ValueError(f"unsupported Codex config key part {part!r}")


def _toml_literal(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_literal(item) for item in value) + "]"
    if isinstance(value, dict):
        items = [f"{json.dumps(str(k))} = {_toml_literal(v)}" for k, v in value.items()]
        return "{ " + ", ".join(items) + " }"
    return json.dumps(str(value))
