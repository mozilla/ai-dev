"""Tests for AgentInputs validation."""

import pytest
from hackbot_agents.bug_fix.__main__ import AgentInputs
from hackbot_agents.bug_fix.agent import select_workflow
from hackbot_runtime.input_schema import input_schema
from jsonschema import Draft202012Validator
from pydantic import ValidationError


def test_revision_requires_comment():
    with pytest.raises(ValidationError, match="comment"):
        AgentInputs(
            bug_id=1,
            revision_id=42,
        )


def test_revision_with_comment_ok():
    inputs = AgentInputs(
        bug_id=1,
        revision_id=42,
        comment="@hackbot please fix",
    )
    assert inputs.revision_id == 42


def test_no_revision_ok_without_comment():
    inputs = AgentInputs(
        bug_id=1,
    )
    assert inputs.revision_id is None
    assert inputs.comment is None


def test_bugzilla_needinfo_rejects_phabricator_context():
    with pytest.raises(ValidationError, match="cannot be combined"):
        AgentInputs(
            bug_id=1,
            revision_id=42,
            comment="@hackbot please fix",
            bugzilla_needinfo_flag_id=123,
        )


def test_bugzilla_needinfo_requires_comment_context():
    with pytest.raises(ValidationError, match="comment"):
        AgentInputs(
            bug_id=1,
            bugzilla_needinfo_flag_id=123,
        )


def test_bugzilla_needinfo_comment_context_is_in_prompt(tmp_path):
    context = (
        "Check whether Bugzilla user user@example.com posted a comment at exactly "
        "2026-08-21T16:36:29."
    )
    prompt = select_workflow(
        bug=1,
        revision_id=None,
        comment=context,
        bugzilla_needinfo_flag_id=123,
        rules_dir=tmp_path,
    )

    assert context in prompt


def test_slack_mention_gets_its_request_and_thread_in_the_slack_prompt(tmp_path):
    messages = (
        "Request:\n"
        "U0ASKER: <@U0HACKBOT> why?\n"
        "\n"
        "The thread, oldest first:\n"
        "U0FIRST: bug 1 crashes on startup\n"
        "U0ASKER: <@U0HACKBOT> why?"
    )
    prompt = select_workflow(
        bug=1,
        revision_id=None,
        comment=messages,
        bugzilla_needinfo_flag_id=None,
        rules_dir=tmp_path,
        slack_thread_ts="1700000000.000100",
    )

    assert "slack_reply" in prompt
    assert messages in prompt


@pytest.mark.parametrize(
    ("extra", "valid"),
    [
        ({}, True),
        ({"revision_id": 42, "comment": "fix"}, True),
        ({"bugzilla_needinfo_flag_id": 1, "comment": "fix"}, True),
        ({"slack_channel": "C1", "slack_thread_ts": "1.2", "comment": "fix"}, True),
        ({"revision_id": 42}, False),
        ({"revision_id": 42, "comment": ""}, False),
        ({"bugzilla_needinfo_flag_id": 1}, False),
        ({"bugzilla_needinfo_flag_id": 0, "comment": "fix"}, False),
        ({"slack_thread_ts": "1.2"}, False),
        ({"comment": "fix"}, False),
        (
            {"revision_id": 42, "bugzilla_needinfo_flag_id": 1, "comment": "fix"},
            False,
        ),
    ],
)
def test_the_schema_has_the_rules_between_inputs(extra, valid):
    validator = Draft202012Validator(input_schema(AgentInputs))
    assert validator.is_valid({"bug_id": 1, **extra}) is valid
