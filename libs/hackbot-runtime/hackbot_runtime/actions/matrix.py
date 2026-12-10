"""Matrix-domain recordable actions.

The Matrix (Element) counterpart of ``hackbot_runtime.actions.slack``: an agent
-- or the deterministic code around it, via :func:`record_message` -- records a
message it wants delivered to a Matrix room; the apply side posts it as the bot
account (see ``handlers/matrix_handler.py``). Nothing is sent during the run.
"""

from typing import Annotated

from agent_tools.registry import ToolError, tool, tools_in
from pydantic import Field

from hackbot_runtime.actions.recorder import ActionsRecorder, confirmation

ACTION_TYPE = "matrix.post_message"


def _params(room: str, text: str) -> dict[str, str]:
    room = room.strip()
    text = text.strip()
    if not room.startswith(("#", "!")):
        raise ToolError(
            'room must be a room alias ("#room:server") or a room ID ("!id:server")'
        )
    if not text:
        raise ToolError("text must not be blank")
    return {"room": room, "text": text}


@tool
async def post_message(
    recorder: ActionsRecorder,
    room: Annotated[
        str,
        Field(
            description=(
                'Where to post: a Matrix room alias ("#example:mozilla.org") or a '
                "room ID."
            )
        ),
    ],
    text: Annotated[
        str,
        Field(
            description=(
                "Message body in Markdown. Keep it to the few lines the room needs, "
                "with links out for detail."
            )
        ),
    ],
    reasoning: Annotated[
        str,
        Field(description="Why this room needs to hear about it (for audit log)."),
    ],
) -> str:
    """Record an intended Matrix message.

    Recorded into the run summary for human review -- does not post to Matrix.
    """
    action = recorder.record(ACTION_TYPE, _params(room, text), reasoning=reasoning)
    return confirmation(action)


def record_message(recorder: ActionsRecorder, room: str, text: str) -> dict:
    """Record a notification the agent was never asked to decide on.

    For a run whose outcome is always worth reporting: the wording is code, not
    a model turn, and the message is recorded once the result exists.
    """
    return recorder.record(ACTION_TYPE, _params(room, text))


TOOLS = tools_in(__name__)
