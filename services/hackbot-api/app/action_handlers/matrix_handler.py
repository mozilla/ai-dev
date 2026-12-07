"""Apply-side Matrix action: posts a recorded message to a room.

Authenticates as a bot account, over the Matrix client-server API:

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
from urllib.parse import quote

import markdown2
import requests

from app.action_handlers.base import ActionResult, ApplyContext

log = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 30


def _request(method: str, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
    homeserver = os.environ.get("MATRIX_HOMESERVER_URL", "").rstrip("/")
    token = os.environ.get("MATRIX_ACCESS_TOKEN", "")
    if not (homeserver and token):
        raise RuntimeError(
            "MATRIX_HOMESERVER_URL / MATRIX_ACCESS_TOKEN are not configured"
        )
    response = requests.request(
        method,
        f"{homeserver}/_matrix/client/v3/{path}",
        json=json_body,
        headers={"Authorization": f"Bearer {token}"},
        timeout=_TIMEOUT_SECONDS,
    )
    if not response.ok:
        # Matrix explains a refusal in the body ("M_FORBIDDEN", "M_NOT_FOUND", ...).
        raise RuntimeError(f"Matrix returned {response.status_code}: {response.text}")
    return response.json()


class PostMessageHandler:
    async def apply(self, params: dict[str, Any], ctx: ApplyContext) -> ActionResult:
        room = params["room"]
        text = params["text"]
        try:
            # Joining resolves an alias to its room ID and accepts a pending
            # invite; it changes nothing once the bot is in the room.
            room_id = _request("POST", f"join/{quote(room, safe='')}", {})["room_id"]
            # The transaction ID is the same on a retry, so the homeserver does
            # not post the message twice.
            event = _request(
                "PUT",
                f"rooms/{quote(room_id, safe='')}/send/m.room.message/"
                f"hackbot-{ctx.run_id}-{ctx.action_id}",
                {
                    # "m.text" rather than the "m.notice" bots usually send:
                    # clients don't notify on notices by default.
                    "msgtype": "m.text",
                    "body": text,
                    "format": "org.matrix.custom.html",
                    "formatted_body": markdown2.markdown(
                        text, extras={"fenced-code-blocks": None}
                    ),
                },
            )
        except Exception as exc:
            log.exception("Failed to post to Matrix room %s", room)
            return ActionResult.failed(str(exc))

        return ActionResult.ok({"room_id": room_id, "event_id": event["event_id"]})
