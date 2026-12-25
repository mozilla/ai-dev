"""Entry point. Fails at startup rather than per request if misconfigured."""

import logging
from typing import Any

import sentry_sdk
import uvicorn

from bugzilla_proxy.app import create_app
from bugzilla_proxy.config import Settings, settings

# At import, not in `main()`: the container runs `uvicorn bugzilla_proxy.main:app`,
# which never calls `main()`, and uvicorn configures only its own loggers. Left
# to the root default of WARNING, every `audit` line would be silently dropped.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)


def _without_request(event: Any, _hint: Any) -> Any:
    event.pop("request", None)
    return event


def init_sentry(settings: Settings) -> None:
    """Report errors as where they happened, and nothing of what was handled.

    By default a report carries the request, with the run's token and its search
    text, the local variables, which can hold a private bug, and recent log lines.
    """
    if not settings.sentry_dsn:
        return
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        send_default_pii=False,
        include_local_variables=False,
        max_breadcrumbs=0,
        before_send=_without_request,
        # Otherwise every request to Bugzilla carries Sentry's trace headers.
        trace_propagation_targets=[],
    )


init_sentry(settings)
app = create_app(settings)


def main() -> None:
    uvicorn.run(app, host="0.0.0.0", port=settings.port, log_config=None)


if __name__ == "__main__":
    main()
