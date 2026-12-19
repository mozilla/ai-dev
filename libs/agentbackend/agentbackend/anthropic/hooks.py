"""PreToolUse hooks."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from pydantic import ValidationError

if TYPE_CHECKING:
    from claude_agent_sdk import HookCallback, HookContext, HookInput, HookJSONOutput
    from pydantic import BaseModel

logger = logging.getLogger(__name__)


def structured_output_hook(
    model_cls: type[BaseModel],
) -> HookCallback:
    """Build a PreToolUse hook that unwraps single-key wrapping of StructuredOutput.

    See https://github.com/anthropics/claude-agent-sdk-python/issues/374.

    First we check if the input validates directly against the model. If it
    does, nothing needs to change. If it doesn't, the agent often wraps the
    payload under a single key (parameter, findings, etc.) instead of passing
    it directly. If that's the case, we take the value under that key and try
    to validate it. If the value is a string, we attempt to decode it as JSON
    first. If validation succeeds, we rewrite the input so the SDK's
    structured-output parser sees the correct shape.

    Args:
        model_cls: Structured-output model the StructuredOutput payload must match.
    """

    def validates(payload: object) -> bool:
        try:
            model_cls.model_validate(payload)
            return True
        except ValidationError:
            return False

    async def hook(
        input_data: HookInput,
        _tool_use_id: str | None,
        _context: HookContext,
    ) -> HookJSONOutput:
        if input_data.get("hook_event_name") != "PreToolUse":
            return {}

        tool_input = input_data.get("tool_input", {})
        if not isinstance(tool_input, dict):
            return {}

        if validates(tool_input):
            return {}

        # Only unwrap when the payload is nested under exactly one wrapper key.
        if len(tool_input) != 1:
            return {}
        ((wrapper_key, wrapper_val),) = tool_input.items()

        if isinstance(wrapper_val, dict):
            if not validates(wrapper_val):
                return {}
        elif isinstance(wrapper_val, str):
            # A string value is decoded as JSON before validating.
            try:
                decoded = json.loads(wrapper_val)
            except (json.JSONDecodeError, ValueError):
                return {}
            if not isinstance(decoded, dict) or not validates(decoded):
                return {}
            wrapper_val = decoded
        else:
            return {}

        logger.info("Unwrapping StructuredOutput from %r key", wrapper_key)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "permissionDecisionReason": (
                    f"Unwrapped StructuredOutput from {wrapper_key!r} key"
                ),
                "updatedInput": wrapper_val,
            }
        }

    return hook
