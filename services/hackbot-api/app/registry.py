"""Read the deployment registry: what infra applied and what is deployed.

One bucket per environment (``settings.registry_bucket``):

- ``applied.json``, written by Terraform: each agent's runners, as its
  ``hackbot.toml`` declares them, with each runner's runtime.
- ``deployments/agents/<agent>.json``, written by the deploy pipeline: the
  images the agent runs now.
- ``batch/<instance>.json``, written by Terraform for each ``cloud_batch``
  runner: the static part of its job (VM, service account, runnables with
  their shared environment and secrets, notifications). The API adds the
  images and the run's own environment.

Only runs on a non-default runner read it: the default one is always the
agent's own Cloud Run Job.
"""

import asyncio
import json
from typing import Any

from google.api_core.exceptions import NotFound

from app.config import settings
from app.gcs import _client


def instance_name(agent: str, runner: str) -> str:
    """What a runner's resources are named after, as Terraform names them."""
    return agent if runner == "default" else f"{agent}--{runner}"


def _read_json_sync(name: str) -> Any | None:
    blob = _client().bucket(settings.registry_bucket).blob(name)
    try:
        return json.loads(blob.download_as_bytes())
    except NotFound:
        return None


async def _read_json(name: str) -> Any | None:
    return await asyncio.to_thread(_read_json_sync, name)


async def applied_runner(agent: str, runner: str) -> dict[str, Any] | None:
    """The runner as infra applied it (name, runtime, ...), or None if it hasn't.

    An applied.json from before runners has one ``runtime`` per agent, which
    is its default runner.
    """
    applied = await _read_json("applied.json") or {}
    entry = applied.get("agents", {}).get(agent)
    if entry is None:
        return None
    runners = entry.get("runner") or [{"name": "default", "runtime": entry["runtime"]}]
    return next((r for r in runners if r["name"] == runner), None)


async def deployed_images(agent: str) -> dict[str, str] | None:
    """The images the agent runs now, by container, or None before its first deploy."""
    record = await _read_json(f"deployments/agents/{agent}.json")
    return None if record is None else record["images"]


async def batch_job_spec(agent: str, runner: str) -> dict[str, Any] | None:
    """The static part of a Cloud Batch runner's job, as Terraform wrote it."""
    return await _read_json(f"batch/{instance_name(agent, runner)}.json")
