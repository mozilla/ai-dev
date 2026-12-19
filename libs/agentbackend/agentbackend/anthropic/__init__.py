"""Anthropic engine of the native backend, driving the Claude Code CLI.

The submodules import ``claude_agent_sdk`` at module load, so they are imported
lazily (from the ``Backend.NATIVE`` dispatcher and at call sites) rather than
re-exported here. This keeps the pydantic path, and environments without the
CLI, from importing the SDK.
"""

from __future__ import annotations
