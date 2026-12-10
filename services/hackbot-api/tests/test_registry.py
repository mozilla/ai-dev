"""Tests for reading the deployment registry."""

import pytest
from app import registry


@pytest.fixture
def objects(monkeypatch):
    """The registry bucket's objects, by name."""
    store: dict = {}

    async def read_json(name):
        return store.get(name)

    monkeypatch.setattr(registry, "_read_json", read_json)
    return store


async def test_a_runner_is_found_in_applied_json(objects):
    objects["applied.json"] = {
        "agents": {
            "bug-fix": {
                "runner": [
                    {"name": "default", "runtime": "cloud_run_job"},
                    {"name": "android", "runtime": "cloud_batch"},
                ],
                "runtime": "cloud_run_job",
            }
        }
    }
    assert (await registry.applied_runner("bug-fix", "android"))["runtime"] == (
        "cloud_batch"
    )
    assert await registry.applied_runner("bug-fix", "gpu") is None
    assert await registry.applied_runner("other", "default") is None


async def test_an_applied_json_from_before_runners_has_only_default(objects):
    objects["applied.json"] = {"agents": {"bug-fix": {"runtime": "cloud_run_job"}}}
    assert await registry.applied_runner("bug-fix", "default") == {
        "name": "default",
        "runtime": "cloud_run_job",
    }
    assert await registry.applied_runner("bug-fix", "android") is None


async def test_without_applied_json_no_runner_is_applied(objects):
    assert await registry.applied_runner("bug-fix", "android") is None


async def test_images_and_specs_are_read_by_name(objects):
    objects["deployments/agents/bug-fix.json"] = {"images": {"agent": "a"}}
    objects["batch/bug-fix--android.json"] = {"taskGroups": []}
    assert await registry.deployed_images("bug-fix") == {"agent": "a"}
    assert await registry.deployed_images("other") is None
    assert await registry.batch_job_spec("bug-fix", "android") == {"taskGroups": []}
    assert await registry.batch_job_spec("bug-fix", "gpu") is None
