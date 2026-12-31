"""Tests for agent names and the generic env serialization."""

import json
import re

import pytest
from app.agents import inputs_to_env
from conftest import AGENT_NAMES


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_agent_names_are_identifiers(name):
    """BMO reads the agent name from a comment's front matter only if it is one."""
    assert re.fullmatch(r"[A-Za-z0-9._-]+", name)


def test_inputs_to_env_uppercases_and_stringifies():
    env = inputs_to_env(
        {"bug_id": 12345, "model": "claude-opus", "run_try_push": True, "budget": 1.5}
    )
    assert env == {
        "BUG_ID": "12345",
        "MODEL": "claude-opus",
        "RUN_TRY_PUSH": "True",
        "BUDGET": "1.5",
    }


def test_inputs_to_env_skips_none():
    # Optional inputs left unset must not leak as empty/"None" env vars.
    assert inputs_to_env({"bug_id": 1, "model": None}) == {"BUG_ID": "1"}


def test_inputs_to_env_json_encodes_lists_and_dicts():
    tasks = {"build-linux64/opt": "OyF95j0oQ-CF_YuBM1b7vg"}
    # In order, since a stack of patches applies in the order it was given.
    sources = [
        {"kind": "git", "commit": "a" * 40},
        {"kind": "phabricator", "revision_id": 12345, "diff_id": 500},
    ]
    env = inputs_to_env({"failure_tasks": tasks, "sources": sources})
    assert json.loads(env["FAILURE_TASKS"]) == tasks
    assert json.loads(env["SOURCES"]) == sources
