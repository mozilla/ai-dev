"""A message that mentions the app, with a request about the bug its thread names."""

import logging

from pydantic import ConfigDict, validate_call
from slack_bolt.context.async_context import AsyncBoltContext
from slack_bolt.context.say.async_say import AsyncSay
from slack_sdk.web.async_client import AsyncWebClient

from app.slack.bug_fix_run import SlackMessage, start_bug_fix_run


class AppMentionEvent(SlackMessage):
    """The Slack event received when a message mentions the app.

    https://docs.slack.dev/reference/events/app_mention
    """


@validate_call(config=ConfigDict(arbitrary_types_allowed=True))
async def app_mention_callback(
    event: AppMentionEvent,
    client: AsyncWebClient,
    context: AsyncBoltContext,
    say: AsyncSay,
    logger: logging.Logger,
) -> None:
    await start_bug_fix_run(
        event,
        client,
        context,
        say,
        logger,
        ask_for_bug="Please mention me again with the bug number or a Bugzilla link.",
    )
