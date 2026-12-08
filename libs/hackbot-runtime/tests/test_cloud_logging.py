"""Tests for logging as Cloud Logging JSON on Cloud Run, and as text elsewhere."""

import json
import logging

import pytest
from hackbot_runtime.cloud_logging import (
    _CLOUD_RUN_VARS,
    _UVICORN_LOGGERS,
    configure_logging,
    on_cloud_run,
)


@pytest.fixture(autouse=True)
def _clean_logging(monkeypatch):
    # Run outside Cloud Run, and undo what configure_logging changes.
    for var in _CLOUD_RUN_VARS:
        monkeypatch.delenv(var, raising=False)
    root = logging.getLogger()
    loggers = [root] + [logging.getLogger(name) for name in _UVICORN_LOGGERS]
    for logger in loggers:
        monkeypatch.setattr(logger, "handlers", logger.handlers[:])
        monkeypatch.setattr(logger, "propagate", logger.propagate)
    level = root.level
    yield
    # setLevel rather than assigning, so logging's level cache is cleared too.
    root.setLevel(level)


@pytest.fixture
def cloud_run(monkeypatch):
    """Run as a Cloud Run Job does: Cloud Run sets CLOUD_RUN_JOB."""
    monkeypatch.setenv("CLOUD_RUN_JOB", "hackbot-agent-bug-fix")


def _configure() -> None:
    logging.getLogger().handlers.clear()
    configure_logging()


def _entries(capsys) -> list[dict]:
    """The JSON entries written to stderr, without the library's diagnostics."""
    lines = capsys.readouterr().err.splitlines()
    entries = [json.loads(line) for line in lines]
    return [e for e in entries if "logging.googleapis.com/diagnostic" not in e]


def test_writes_one_json_entry_per_record(cloud_run, capsys):
    _configure()
    logging.getLogger("hackbot_runtime").warning("cloning %s", "firefox")

    [entry] = _entries(capsys)
    assert entry["message"] == "cloning firefox"
    assert entry["severity"] == "WARNING"
    assert entry["logging.googleapis.com/labels"]["python_logger"] == "hackbot_runtime"


def test_traceback_stays_in_one_entry(cloud_run, capsys):
    _configure()
    try:
        raise ValueError("nope")
    except ValueError:
        logging.getLogger("hackbot_runtime").exception("Agent raised an exception")

    [entry] = _entries(capsys)
    assert entry["severity"] == "ERROR"
    assert entry["message"].startswith("Agent raised an exception\nTraceback")
    assert "ValueError: nope" in entry["message"]


def test_uvicorn_loggers_are_routed_through_json(cloud_run, capsys):
    access = logging.getLogger("uvicorn.access")
    access.addHandler(logging.StreamHandler())
    access.propagate = False

    _configure()
    access.info('127.0.0.1 - "GET /ping HTTP/1.1" 200')

    [entry] = _entries(capsys)
    assert entry["message"] == '127.0.0.1 - "GET /ping HTTP/1.1" 200'


@pytest.mark.parametrize("var", ["K_SERVICE", "CLOUD_RUN_JOB", "CLOUD_RUN_WORKER_POOL"])
def test_detects_cloud_run_services_jobs_and_worker_pools(monkeypatch, var):
    assert not on_cloud_run()
    monkeypatch.setenv(var, "hackbot-api")
    assert on_cloud_run()


def test_logs_text_outside_cloud_run(capsys):
    _configure()
    logging.getLogger("hackbot_runtime").warning("cloning %s", "firefox")

    [line] = capsys.readouterr().err.splitlines()
    assert line.endswith(" - hackbot_runtime - WARNING - cloning firefox")


def test_json_fields_keep_the_message_text(cloud_run, capsys):
    _configure()
    logging.getLogger("hackbot_runtime").info(
        "Run started", extra={"json_fields": {"hackbot_event": "run_started"}}
    )

    [entry] = _entries(capsys)
    assert entry["message"] == "Run started"
    assert entry["hackbot_event"] == "run_started"
