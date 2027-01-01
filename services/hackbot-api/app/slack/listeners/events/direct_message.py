"""A message sent to the app directly, handled like a mention of it."""

import logging

from slack_bolt.context.async_context import AsyncBoltContext
from slack_bolt.context.say.async_say import AsyncSay
from slack_sdk.web.async_client import AsyncWebClient

from app.slack.bug_fix_run import SlackMessage, start_bug_fix_run


class DirectMessageEvent(SlackMessage):
    """The Slack event received when someone writes to the app directly.

    https://docs.slack.dev/reference/events/message.im
    """


async def direct_message_callback(
    event: dict,
    client: AsyncWebClient,
    context: AsyncBoltContext,
    say: AsyncSay,
    logger: logging.Logger,
) -> None:
    # Only a new message written to the app directly is a request. An edit or a
    # deletion has a subtype.
    if "subtype" in event or event["channel_type"] != "im":
        return

    await start_bug_fix_run(
        DirectMessageEvent.model_validate(event),
        client,
        context,
        say,
        logger,
        ask_for_bug="Please send me the bug number or a Bugzilla link.",
    )
