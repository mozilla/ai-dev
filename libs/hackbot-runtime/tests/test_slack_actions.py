"""Tests for the recording side of the Slack actions."""

import pytest
from agent_tools.registry import ToolError
from hackbot_runtime.actions import slack
from hackbot_runtime.actions.recorder import ActionsRecorder


async def test_post_message_records_action():
    rec = ActionsRecorder()
    confirmation = await slack.post_message(
        rec,
        channel="#sheriff-notifications",
        text="a test regressed",
        reasoning="sheriffs decide on the backout",
    )
    assert confirmation == (
        f"Recorded slack.post_message (ID: {rec.list_actions()[0]['action_id']})."
    )
    assert rec.actions == [
        {
            "type": "slack.post_message",
            "params": {"channel": "#sheriff-notifications", "text": "a test regressed"},
            "reasoning": "sheriffs decide on the backout",
        }
    ]


@pytest.mark.parametrize("channel,text", [("", "hi"), ("#c", "")])
async def test_post_message_rejects_blank_arguments(channel, text):
    rec = ActionsRecorder()
    with pytest.raises(ToolError):
        await slack.post_message(rec, channel=channel, text=text, reasoning="why")
    assert rec.actions == []


async def test_reply_goes_to_the_thread_set_for_the_run():
    rec = ActionsRecorder()
    rec.add_hook("slack.reply", slack.reply_in_thread("C1", "1700000000.000100"))
    await slack.reply(rec, text="done", reasoning="the requester asked")
    assert rec.actions == [
        {
            "type": "slack.reply",
            "params": {
                "text": "done",
                "channel": "C1",
                "thread_ts": "1700000000.000100",
            },
            "reasoning": "the requester asked",
        }
    ]


def test_tools_are_exposed_under_the_slack_namespace():
    assert [t.dotted for t in slack.TOOLS] == ["slack.post_message", "slack.reply"]


# --- blocks ---


def test_blocks_are_recorded_alongside_the_text():
    rec = ActionsRecorder()
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "*bug 1*"}}]
    action = slack.record_message(rec, "#triage", "bug 1 triaged", blocks=blocks)
    assert action["params"]["blocks"] == blocks
    # The fallback text is not replaced by the layout.
    assert action["params"]["text"] == "bug 1 triaged"


def test_a_message_with_no_blocks_records_no_blocks_key():
    rec = ActionsRecorder()
    action = slack.record_message(rec, "#c", "plain notification")
    assert "blocks" not in action["params"]


def test_blocks_alone_are_enough_to_record_a_message():
    rec = ActionsRecorder()
    blocks = [{"type": "divider"}]
    action = slack.record_message(rec, "#c", None, blocks=blocks)
    assert action["params"]["blocks"] == blocks


def test_a_message_with_neither_text_nor_blocks_is_refused():
    rec = ActionsRecorder()
    with pytest.raises(ToolError):
        slack.record_message(rec, "#c", None)
    assert rec.actions == []


# --- blocks from the agent ---

LAYOUT = [
    {
        "type": "header",
        "text": {"type": "plain_text", "text": ":beetle: Bug 1", "emoji": True},
    },
    {"type": "section", "text": {"type": "mrkdwn", "text": "*Fixed* in <url|D1>"}},
    {
        "type": "section",
        "fields": [
            {"type": "mrkdwn", "text": "*Tests*\npassed"},
            {"type": "mrkdwn", "text": "*Try*\n{{actions.abc.url}}"},
        ],
    },
    {"type": "divider"},
    {"type": "context", "elements": [{"type": "mrkdwn", "text": "2 files changed"}]},
]


async def _post_message(rec, blocks):
    await slack.post_message(
        rec, channel="#c", text="summary", reasoning="why", blocks=blocks
    )


async def _reply(rec, blocks):
    await slack.reply(rec, text="summary", reasoning="why", blocks=blocks)


both_tools = pytest.mark.parametrize("send", [_post_message, _reply])


@both_tools
async def test_agent_blocks_are_recorded_as_given(send):
    rec = ActionsRecorder()
    await send(rec, LAYOUT)
    assert rec.actions[0]["params"]["blocks"] == LAYOUT
    assert rec.actions[0]["params"]["text"] == "summary"


BUTTON = {
    "type": "button",
    "text": {"type": "plain_text", "text": "Details"},
    "action_id": "start_agent_run:bug-fix:key",
    "value": '{"agent_name": "bug-fix", "inputs": {}, "dedupe_key": "key"}',
}
TEXT = {"type": "mrkdwn", "text": "hi"}


@both_tools
@pytest.mark.parametrize(
    "block",
    [
        {"type": "actions", "elements": [BUTTON]},
        {"type": "section", "text": TEXT, "accessory": BUTTON},
        {"type": "context", "elements": [BUTTON]},
    ],
    ids=["actions block", "section accessory", "context element"],
)
async def test_agent_cannot_add_a_button(send, block):
    rec = ActionsRecorder()
    with pytest.raises(ToolError):
        await send(rec, [block])
    assert rec.actions == []


@pytest.mark.parametrize(
    "blocks",
    [
        [],
        [{"type": "section"}],
        [{"type": "header", "text": {"type": "plain_text", "text": "x" * 151}}],
        [{"type": "section", "text": {"type": "mrkdwn", "text": "x" * 3001}}],
        [{"type": "section", "fields": [TEXT] * 11}],
        [{"type": "divider"}] * 51,
    ],
)
async def test_blocks_slack_would_reject_are_reported_to_the_agent(blocks):
    rec = ActionsRecorder()
    with pytest.raises(ToolError) as exc:
        await _reply(rec, blocks)
    assert exc.value.payload["details"]
    assert rec.actions == []
