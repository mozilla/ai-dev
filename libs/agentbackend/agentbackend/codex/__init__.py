"""Codex engine of the native backend, driving the OpenAI Codex SDK.

The submodules import ``openai_codex`` at module load, so they are imported
lazily (from the ``Backend.NATIVE`` dispatcher and at call sites) rather than
re-exported here. This keeps the anthropic and pydantic paths, and environments
without the Codex runtime, from importing the SDK.
"""

from __future__ import annotations
