"""Slack-domain recordable actions.

An agent -- or the deterministic code around it, via :func:`record_message` --
records a message it wants delivered to a Slack channel; the apply side posts it
with ``chat.postMessage`` (see ``handlers/slack_handler.py``). Nothing is sent
during the run, so a notification gets the same properties as every other
action: it is visible in the UI before it lands, it is applied at most once
(an already-applied row is never reposted, so a redelivered completion event
cannot double-post), and its text may reference an earlier action's apply-time
result through ``{{actions.<action_id>.<field>}}`` -- e.g. the URL of a bug comment
this run posted.
"""

from typing import Annotated, Literal

from agent_tools.registry import ToolError, tool, tools_in
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from hackbot_runtime.actions.recorder import ActionHook, ActionsRecorder, confirmation

ACTION_TYPE = "slack.post_message"
REPLY_ACTION_TYPE = "slack.reply"
HACKBOT_UI_URL = "https://hackbot.moz.tools"


# The Block Kit blocks an agent may use, with Slack's own limits, so that a
# layout Slack would reject is reported while the agent can still fix it.
# https://docs.slack.dev/reference/block-kit/blocks
#
# They only display text. Interactive elements are left out on purpose: a button
# in a message from this app can start an agent run or apply another run's
# actions (see ``slack_kit``), so only code may offer one.
class _BlockKitObject(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlainText(_BlockKitObject):
    type: Literal["plain_text"]
    text: Annotated[str, Field(min_length=1, max_length=150)]
    emoji: bool | None = None


class MrkdwnText(_BlockKitObject):
    type: Literal["mrkdwn"]
    text: Annotated[str, Field(min_length=1, max_length=3000)]


class MrkdwnField(_BlockKitObject):
    type: Literal["mrkdwn"]
    text: Annotated[str, Field(min_length=1, max_length=2000)]


class HeaderBlock(_BlockKitObject):
    type: Literal["header"]
    text: PlainText


class SectionBlock(_BlockKitObject):
    """A paragraph, a two-column grid of short fields, or both."""

    type: Literal["section"]
    text: MrkdwnText | None = None
    fields: Annotated[list[MrkdwnField] | None, Field(min_length=1, max_length=10)] = (
        None
    )

    @model_validator(mode="after")
    def _has_content(self) -> SectionBlock:
        if self.text is None and self.fields is None:
            raise ValueError("a section needs text or fields")
        return self


class ContextBlock(_BlockKitObject):
    """Secondary information, in small print."""

    type: Literal["context"]
    elements: Annotated[list[MrkdwnText], Field(min_length=1, max_length=10)]


class DividerBlock(_BlockKitObject):
    type: Literal["divider"]


DisplayBlock = Annotated[
    HeaderBlock | SectionBlock | ContextBlock | DividerBlock,
    Field(discriminator="type"),
]
_Blocks = Annotated[
    list[DisplayBlock] | None,
    Field(
        min_length=1,
        max_length=50,
        description=(
            "Optional Block Kit layout, for a message that is easier to read with "
            "some structure. Slack then shows the blocks instead of `text`, and "
            "`text` only in notifications, so put everything the reader needs in "
            "the blocks and a one-line summary in `text`."
        ),
    ),
]
_BLOCKS_ADAPTER = TypeAdapter(_Blocks)


def _validated_blocks(blocks: list[DisplayBlock] | None) -> list[dict] | None:
    # The tool adapters pass the agent's arguments through unvalidated, so this
    # is what enforces the schema.
    try:
        validated = _BLOCKS_ADAPTER.validate_python(blocks)
    except ValidationError as exc:
        raise ToolError(
            "invalid Slack blocks",
            payload={
                "error": "invalid Slack blocks",
                "details": exc.errors(include_url=False, include_context=False),
            },
        ) from exc
    return _BLOCKS_ADAPTER.dump_python(validated, mode="json", exclude_none=True)


def _params(
    channel: str,
    text: str | None,
    blocks: list[dict] | None = None,
    unfurl: bool = False,
) -> dict[str, str | bool | list[dict]]:
    if not channel:
        raise ToolError("channel must not be blank")
    if not text and not blocks:
        raise ToolError("either 'text' or 'blocks' must be provided")

    params: dict[str, str | bool | list[dict]] = {"channel": channel, "text": text}

    if blocks:
        params["blocks"] = blocks

    if unfurl:
        params["unfurl_links"] = True
        params["unfurl_media"] = True

    return params


@tool
async def post_message(
    recorder: ActionsRecorder,
    channel: Annotated[
        str,
        Field(
            description=(
                'Where to post: a Slack channel ("#example-channel") or a channel ID.'
            )
        ),
    ],
    text: Annotated[
        str,
        Field(
            description=(
                "Message body in Slack mrkdwn: *bold*, `code`, and <url|label> for "
                "links. Keep it to the few lines the channel needs, with links out "
                "for detail."
            )
        ),
    ],
    reasoning: Annotated[
        str,
        Field(description="Why this channel needs to hear about it (for audit log)."),
    ],
    blocks: _Blocks = None,
) -> str:
    """Record an intended Slack message.

    Recorded into the run summary for human review -- does not post to Slack.
    """
    params = _params(channel, text, _validated_blocks(blocks))
    action = recorder.record(ACTION_TYPE, params, reasoning=reasoning)
    return confirmation(action)


def record_message(
    recorder: ActionsRecorder,
    channel: str,
    text: str | None = None,
    blocks: list[dict] | None = None,
    *,
    unfurl: bool = False,
) -> dict:
    """Record a notification the agent was never asked to decide on.

    For a run whose outcome is always worth reporting: the wording is code, not
    a model turn, and the message is recorded once the result exists.

    ``unfurl`` turns Slack's previews back on, recorded as its link and media
    flags separately.
    """
    return recorder.record(ACTION_TYPE, _params(channel, text, blocks, unfurl))


def reply_in_thread(channel: str, thread_ts: str) -> ActionHook:
    """A hook that sends a run's ``slack.reply`` actions to one thread."""

    def hook(action: dict) -> None:
        action["params"].update(channel=channel, thread_ts=thread_ts)

    return hook


@tool
async def reply(
    recorder: ActionsRecorder,
    text: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                "Message body in Slack mrkdwn: *bold*, `code`, and <url|label> for "
                "links."
            ),
        ),
    ],
    reasoning: Annotated[
        str,
        Field(description="Why this reply is worth posting (for audit log)."),
    ],
    blocks: _Blocks = None,
) -> str:
    """Record a reply in the Slack thread this run was started from.

    You do not choose the channel or the thread. Recorded into the run summary
    -- does not post to Slack.
    """
    params: dict[str, str | list[dict]] = {"text": text}
    if validated := _validated_blocks(blocks):
        params["blocks"] = validated
    action = recorder.record(REPLY_ACTION_TYPE, params, reasoning=reasoning)
    return confirmation(action)


TOOLS = tools_in(__name__)
