"""Tests for the recording side of the Matrix actions."""

import pytest
from agent_tools.registry import ToolError
from hackbot_runtime.actions import matrix
from hackbot_runtime.actions.recorder import ActionsRecorder


async def test_post_message_records_action():
    rec = ActionsRecorder()
    confirmation = await matrix.post_message(
        rec,
        room="#sheriffs:mozilla.org",
        text="a test regressed",
        reasoning="sheriffs decide on the backout",
    )
    assert confirmation == (
        f"Recorded matrix.post_message (ID: {rec.list_actions()[0]['action_id']})."
    )
    assert rec.actions == [
        {
            "type": "matrix.post_message",
            "params": {"room": "#sheriffs:mozilla.org", "text": "a test regressed"},
            "reasoning": "sheriffs decide on the backout",
        }
    ]


def test_record_message_accepts_a_room_id():
    rec = ActionsRecorder()
    action = matrix.record_message(rec, "!abc:mozilla.org", "plain notification")
    assert action["params"] == {
        "room": "!abc:mozilla.org",
        "text": "plain notification",
    }


@pytest.mark.parametrize(
    "room,text", [("", "hi"), ("sheriffs", "hi"), ("#sheriffs:mozilla.org", " ")]
)
def test_a_bad_room_or_blank_text_is_refused(room, text):
    rec = ActionsRecorder()
    with pytest.raises(ToolError):
        matrix.record_message(rec, room, text)
    assert rec.actions == []


def test_tools_are_exposed_under_the_matrix_namespace():
    assert [t.dotted for t in matrix.TOOLS] == ["matrix.post_message"]
