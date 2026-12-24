"""Apply-side Matrix action: posts a recorded message to a room.

Authenticates as a bot account, through the ``matrix-nio`` async client:

``MATRIX_HOMESERVER_URL``
    Base URL of the bot account's homeserver, e.g. ``https://mozilla.modular.im``
    for chat.mozilla.org.
``MATRIX_ACCESS_TOKEN``
    An access token of the bot account.

The bot joins the room before posting, so a public room needs no setup and a
private one only needs the bot invited.
"""

import logging
import os
from typing import Any

import markdown2
from nio import AsyncClient, AsyncClientConfig, ErrorResponse

from app.action_handlers.base import ActionResult, ApplyContext

log = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 30
_MAX_RETRIES = 3


def _client() -> AsyncClient:
    homeserver = os.environ.get("MATRIX_HOMESERVER_URL", "").rstrip("/")
    token = os.environ.get("MATRIX_ACCESS_TOKEN", "")
    if not (homeserver and token):
        raise RuntimeError(
            "MATRIX_HOMESERVER_URL / MATRIX_ACCESS_TOKEN are not configured"
        )
    client = AsyncClient(
        homeserver,
        # nio retries a timeout or a rate limit forever by default; fail the
        # action after a few instead.
        config=AsyncClientConfig(
            request_timeout=_TIMEOUT_SECONDS,
            max_timeouts=_MAX_RETRIES,
            max_limit_exceeded=_MAX_RETRIES,
        ),
    )
    client.access_token = token
    return client


def _checked(response: Any) -> Any:
    # nio returns a refusal ("M_FORBIDDEN", "M_NOT_FOUND", ...) rather than
    # raising it.
    if isinstance(response, ErrorResponse):
        http = response.transport_response
        raise RuntimeError(
            f"Matrix returned {http.status if http else 'an error'}: {response}"
        )
    return response


class PostMessageHandler:
    async def apply(self, params: dict[str, Any], ctx: ApplyContext) -> ActionResult:
        room = params["room"]
        text = params["text"]
        try:
            client = _client()
            try:
                # Joining resolves an alias to its room ID and accepts a pending
                # invite; it changes nothing once the bot is in the room.
                room_id = _checked(await client.join(room)).room_id
                event = _checked(
                    await client.room_send(
                        room_id,
                        "m.room.message",
                        {
                            # "m.text" rather than the "m.notice" bots usually
                            # send: clients don't notify on notices by default.
                            "msgtype": "m.text",
                            "body": text,
                            "format": "org.matrix.custom.html",
                            "formatted_body": markdown2.markdown(
                                text, extras={"fenced-code-blocks": None}
                            ),
                        },
                        # The transaction ID is the same on a retry, so the
                        # homeserver does not post the message twice.
                        tx_id=f"hackbot-{ctx.run_id}-{ctx.action_id}",
                    )
                )
            finally:
                await client.close()
        except Exception as exc:
            log.exception("Failed to post to Matrix room %s", room)
            # A timeout has no message of its own.
            return ActionResult.failed(str(exc) or repr(exc))

        return ActionResult.ok({"room_id": room_id, "event_id": event.event_id})
