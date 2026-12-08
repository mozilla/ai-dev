"""Logging in Cloud Logging's structured JSON format on Cloud Run.

Cloud Run turns each JSON line a container writes to stderr into a structured
log entry, so logs get a real severity, a traceback stays in one entry, and
fields passed as `extra={"json_fields": {...}}` can be filtered on. Anywhere
else, such as a local run, logs stay human-readable text.
"""

import logging
import os

_TEXT_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

# The uvicorn CLI configures these with their own plain-text handlers, which
# don't propagate to the root logger.
_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


# Set by Cloud Run for services, jobs, and worker pools respectively.
_CLOUD_RUN_VARS = ("K_SERVICE", "CLOUD_RUN_JOB", "CLOUD_RUN_WORKER_POOL")


def on_cloud_run() -> bool:
    """Whether this process runs on Cloud Run (a service, job, or worker pool)."""
    return any(var in os.environ for var in _CLOUD_RUN_VARS)


def configure_logging() -> None:
    """Log as Cloud Logging structured JSON on Cloud Run, and as text elsewhere."""
    if not on_cloud_run():
        logging.basicConfig(level=logging.INFO, format=_TEXT_FORMAT)
        return

    # Imported only here so local runs don't load the library.
    from google.cloud.logging.handlers import StructuredLogHandler

    # The handler builds the JSON itself, the format only keeps the default
    # formatter from prefixing each message.
    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        handlers=[StructuredLogHandler()],
    )
    for name in _UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
