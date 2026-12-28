"""Read the deployment registry: what is deployed, and how.

One bucket per environment (``settings.registry_bucket``):

- ``deployments/agents/<agent>.json``, written by the deploy pipeline: the
  images the agent runs now, its ``shape`` (its runners, with each runner's
  runtime, as its ``hackbot.toml`` declares them) and its ``definition`` (its
  inputs and action policy, see ``app/agents.py``). Terraform builds the
  agent's infrastructure from the same record.
- ``batch/<instance>.json``, written by Terraform for each ``cloud_batch``
  runner: the static part of its job (VM, service account, runnables with
  their shared environment and secrets, notifications). The API adds the
  images and the run's own environment.

Everything about an agent starts from its record (``get_agent`` in
``app/agents.py``), and so do runs on a non-default runner. A local API has no
bucket, and finds nothing here.
"""

import asyncio
import json
from typing import Any

from google.api_core.exceptions import NotFound

from app import gcs
from app.config import settings

_AGENT_RECORDS = "deployments/agents/"


def instance_name(agent: str, runner: str) -> str:
    """What a runner's resources are named after, as Terraform names them."""
    return agent if runner == "default" else f"{agent}--{runner}"


def _read_json_sync(name: str) -> Any | None:
    blob = gcs._client().bucket(settings.registry_bucket).blob(name)
    try:
        return json.loads(blob.download_as_bytes())
    except NotFound:
        return None


async def _read_json(name: str) -> Any | None:
    if not settings.registry_bucket:
        return None
    return await asyncio.to_thread(_read_json_sync, name)


def _list_names_sync(prefix: str) -> list[str]:
    bucket = gcs._client().bucket(settings.registry_bucket)
    return [blob.name for blob in bucket.list_blobs(prefix=prefix)]


async def _list_names(prefix: str) -> list[str]:
    if not settings.registry_bucket:
        return []
    return await asyncio.to_thread(_list_names_sync, prefix)


async def record(agent: str) -> dict[str, Any] | None:
    """The agent's deployment record, or None if it was never deployed here."""
    return await _read_json(f"{_AGENT_RECORDS}{agent}.json")


async def deployed_agents() -> list[str]:
    """The name of every agent with a deployment record."""
    names = await _list_names(_AGENT_RECORDS)
    return sorted(
        name.removeprefix(_AGENT_RECORDS).removesuffix(".json")
        for name in names
        if name.endswith(".json")
    )


async def _runners(agent: str) -> list[dict[str, Any]] | None:
    """The agent's runners, or None if it isn't deployed here."""
    deployment = await record(agent)
    if not deployment:
        return None
    return deployment["shape"]["runner"]


async def deployed_runner(agent: str, runner: str) -> dict[str, Any] | None:
    """The runner as deployed (name, runtime, ...), or None if there's no such runner."""
    runners = await _runners(agent)
    if not runners:
        return None
    return next((r for r in runners if r["name"] == runner), None)


async def deployed_images(agent: str) -> dict[str, str] | None:
    """The images a Batch run of the agent takes, by container, or None if never deployed.

    Those of its deployment record, the same ones Terraform puts on the
    agent's Cloud Run Jobs.
    """
    deployment = await record(agent)
    return deployment["images"] if deployment else None


async def batch_job_spec(agent: str, runner: str) -> dict[str, Any] | None:
    """The static part of a Cloud Batch runner's job, as Terraform wrote it."""
    return await _read_json(f"batch/{instance_name(agent, runner)}.json")
