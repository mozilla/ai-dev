import logging
from collections.abc import Callable

import sentry_sdk
import uvicorn
from pydantic_settings import BaseSettings
from starlette.types import ASGIApp

from hackbot_runtime.tracing import resolve_agent_name


class BrokerContext(BaseSettings):
    host: str = "0.0.0.0"
    port: int = 8765


def run_broker(entrypoint: Callable[[BrokerContext], ASGIApp]) -> None:
    """Serve a broker's app with the setup every broker shares."""
    # Reads SENTRY_DSN, and does nothing without it. Local variables are left out
    # because they can hold the broker's API keys.
    sentry_sdk.init(include_local_variables=False)
    sentry_sdk.set_tag("agent", resolve_agent_name(entrypoint))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    ctx = BrokerContext()
    app = entrypoint(ctx)
    uvicorn.run(app, host=ctx.host, port=ctx.port, log_config=None)
