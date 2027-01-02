"""Listeners for the events Slack sends this app, such as a mention of it."""

from slack_bolt.async_app import AsyncApp

from app.slack.listeners.events.app_mention import app_mention_callback
from app.slack.listeners.events.direct_message import direct_message_callback


def register(app: AsyncApp) -> None:
    app.event("app_mention")(app_mention_callback)
    app.event("message")(direct_message_callback)
