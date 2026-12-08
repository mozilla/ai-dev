import logging
import os
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI
from hackbot_client import HackbotClient

from app import __version__
from app.config import settings
from app.database.connection import close_db, init_db
from app.routers import (
    events_router,
    maintenance_router,
    runs_router,
    webhooks_router,
)

if settings.sentry_dsn:
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        send_default_pii=True,
    )

# On Cloud Run (which sets K_SERVICE), log Cloud Logging structured JSON on
# stderr. Locally, keep human-readable text.
if "K_SERVICE" in os.environ:
    # Imported only here so local runs don't load the library.
    from google.cloud.logging.handlers import StructuredLogHandler

    # The handler builds the JSON itself, the format only keeps the default
    # formatter from prefixing each message.
    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        handlers=[StructuredLogHandler()],
    )
    # The uvicorn CLI gives its own loggers plain-text handlers that don't
    # propagate, so route them through the root logger too.
    for _uvicorn_logger in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(_uvicorn_logger).handlers.clear()
        logging.getLogger(_uvicorn_logger).propagate = True
else:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    hackbot_client = HackbotClient(
        base_url=settings.hackbot_api_url,
        api_key=settings.external_api_key,
    )
    try:
        yield {"hackbot_client": hackbot_client}
    finally:
        await hackbot_client.close()
        await close_db()


app = FastAPI(
    title="Hackbot API",
    description="Agent orchestration platform that runs agents as Cloud Run Jobs",
    version=__version__,
    lifespan=lifespan,
)

app.include_router(runs_router)
app.include_router(events_router)
app.include_router(webhooks_router)
app.include_router(maintenance_router)


@app.get("/health")
async def health_check():
    """Health check endpoint for Cloud Run."""
    return {"message": "Service is healthy", "status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=settings.port)
