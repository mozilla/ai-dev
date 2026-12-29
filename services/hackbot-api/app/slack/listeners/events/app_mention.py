"""A message that mentions the app, with a request about the bug its thread names."""

import logging
import re

from hackbot_client import HackbotClient, Identity, IdentityProvider, Source
from pydantic import BaseModel, ConfigDict, validate_call
from slack_bolt.context.async_context import AsyncBoltContext
from slack_bolt.context.say.async_say import AsyncSay
from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient

from app.config import settings

_BUG_ID = re.compile(
    r"(?:\bbug\s*#?|show_bug\.cgi\?id=|bugzil\.la/)(\d+)", re.IGNORECASE
)
# A mention that is nothing but a number, as in an answer to "which bug?".
_ONLY_BUG_ID = re.compile(r"(?:\s*<@\w+>)+\s*#?(\d+)\s*")


class AppMentionEvent(BaseModel):
    """The Slack event received when a message mentions the app.

    https://docs.slack.dev/reference/events/app_mention
    """

    channel: str
    ts: str
    text: str
    # Set only when the message is a reply in a thread.
    thread_ts: str | None = None
    # A message written by a bot has a ``bot_id`` and may have no ``user``.
    user: str | None = None
    bot_id: str | None = None


async def _thread_messages(
    client: AsyncWebClient, channel: str, thread_ts: str
) -> list[dict]:
    messages: list[dict] = []
    async for page in await client.conversations_replies(channel=channel, ts=thread_ts):
        messages += page["messages"]
    return messages


def _bug_id(event: AppMentionEvent, messages: list[dict]) -> int | None:
    """The bug a mention is about: its own number, or the last one its thread names.

    The thread names a bug as ``bug 123`` or a Bugzilla link.
    """
    only_bug_id = _ONLY_BUG_ID.fullmatch(event.text)
    if only_bug_id:
        return int(only_bug_id[1])
    for message in reversed(messages):
        bug_ids = _BUG_ID.findall(message.get("text", ""))
        if bug_ids:
            return int(bug_ids[-1])
    return None


def _request_and_thread(event: AppMentionEvent, messages: list[dict]) -> str:
    """The mention, then the thread it was written in, one line per message."""
    comment = f"Request:\n{event.user}: {event.text}"
    if len(messages) > 1:
        thread = "\n".join(
            f"{message.get('user') or message.get('bot_id')}: {message.get('text', '')}"
            for message in messages
        )
        comment += f"\n\nThe thread, oldest first:\n{thread}"
    return comment


@validate_call(config=ConfigDict(arbitrary_types_allowed=True))
async def app_mention_callback(
    event: AppMentionEvent,
    client: AsyncWebClient,
    context: AsyncBoltContext,
    say: AsyncSay,
    logger: logging.Logger,
) -> None:
    """Start a bug-fix run for the bug a mention names, and say so in its thread."""
    if not event.user:
        logger.warning(
            "Ignored Slack mention %s in %s: no user to record as the requester "
            "(bot_id=%s)",
            event.ts,
            event.channel,
            event.bot_id,
        )
        return

    try:
        await client.reactions_add(
            channel=event.channel, timestamp=event.ts, name="eyes"
        )
    except SlackApiError as exc:
        # Slack delivers the event again when the answer takes too long.
        if exc.response["error"] != "already_reacted":
            logger.warning(
                "Could not react to Slack mention %s in %s: %s",
                event.ts,
                event.channel,
                exc.response["error"],
            )

    thread_ts = event.thread_ts or event.ts
    messages = await _thread_messages(client, event.channel, thread_ts)
    bug_id = _bug_id(event, messages)
    if bug_id is None:
        await say(
            text="Please mention me again with the bug number or a Bugzilla link.",
            thread_ts=thread_ts,
        )
        return

    hackbot_client: HackbotClient = context["hackbot_client"]
    run = await hackbot_client.trigger_run(
        "bug-fix",
        {
            "bug_id": bug_id,
            "comment": _request_and_thread(event, messages),
            "slack_channel": event.channel,
            "slack_thread_ts": thread_ts,
        },
        dedupe_key=f"slack:{event.channel}:{event.ts}",
        source=Source.slack,
        identity=Identity(provider=IdentityProvider.slack, id=event.user),
    )
    if not run.is_new:
        logger.info(
            "Duplicate Slack mention %s in %s resolved to run %s",
            event.ts,
            event.channel,
            run.run_id,
        )
        return

    run_url = f"{settings.hackbot_ui_url}/runs/{run.run_id}"
    await say(
        text=f"Started a <{run_url}|bug-fix run> for bug {bug_id}",
        thread_ts=thread_ts,
    )
