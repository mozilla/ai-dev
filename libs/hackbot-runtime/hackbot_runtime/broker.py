import logging
from collections.abc import Callable

import uvicorn
from pydantic_settings import BaseSettings
from starlette.types import ASGIApp


class BrokerContext(BaseSettings):
    host: str = "0.0.0.0"
    port: int = 8765


def run_broker(entrypoint: Callable[[BrokerContext], ASGIApp]) -> None:
    """Serve a broker's app with the setup every broker shares."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    ctx = BrokerContext()
    app = entrypoint(ctx)
    uvicorn.run(app, host=ctx.host, port=ctx.port, log_config=None)
