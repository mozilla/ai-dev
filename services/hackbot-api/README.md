# Hackbot API

The service that starts Hackbot's agents, tracks their runs, and applies the actions they
record. The [UI](../hackbot-ui) is one of its clients.

How it works, and why: [the API reference](../../docs/hackbot/platform/api.md).

## Run it locally

```bash
cd services/hackbot-api
docker compose up --build
```

This runs the API at http://localhost:8080 with its own database and
[sample runs](../../docs/hackbot/platform/api.md#sample-runs). It needs no credentials, and
[can't change the real services](../../docs/hackbot/platform/api.md#what-works-locally). Edits to `app/`
reload live. To run the UI with it, start [the UI's Compose file](../hackbot-ui/README.md)
instead, which includes this one.

```bash
curl -H "X-API-Key: local" http://localhost:8080/runs
```

The interactive API docs are at http://localhost:8080/docs.

## Test it

```bash
cd services/hackbot-api
uv run --extra dev pytest
```
