import pytest
import sentry_sdk
from hackbot_runtime import broker
from hackbot_runtime.broker import run_broker
from sentry_sdk.transport import Transport
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient


def test_run_broker_serves_app_on_env_port(monkeypatch):
    monkeypatch.setenv("PORT", "9999")
    app = object()
    served = {}

    def fake_uvicorn_run(app, host, port, log_config):
        served.update(app=app, host=host, port=port)

    monkeypatch.setattr(broker.uvicorn, "run", fake_uvicorn_run)

    run_broker(lambda ctx: app)

    assert served == {"app": app, "host": "0.0.0.0", "port": 9999}


def test_broker_exception_reported_to_sentry_with_agent_tag(monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "https://key@sentry.example/1")
    events = []

    class _Capture(Transport):
        def capture_envelope(self, envelope):
            events.extend(item.payload.json for item in envelope.items)

    real_init = sentry_sdk.init

    def init(**kwargs):
        real_init(transport=_Capture(), **kwargs)

    monkeypatch.setattr(broker.sentry_sdk, "init", init)

    def fake_uvicorn_run(app, **kwargs):
        with pytest.raises(RuntimeError, match="broker down"):
            TestClient(app).get("/")

    monkeypatch.setattr(broker.uvicorn, "run", fake_uvicorn_run)

    def fail(request):
        raise RuntimeError("broker down")

    def main(ctx):
        return Starlette(routes=[Route("/", fail)])

    run_broker(main)
    sentry_sdk.flush()

    (event,) = [e for e in events if e.get("exception")]
    assert event["tags"]["agent"] == "tests"
    frames = event["exception"]["values"][-1]["stacktrace"]["frames"]
    assert not any("vars" in frame for frame in frames)
