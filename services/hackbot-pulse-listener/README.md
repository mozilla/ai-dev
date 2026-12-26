# Hackbot Pulse Listener

Subscribes to Taskcluster failures, keeps those worth acting on, and starts an agent for
each through hackbot-api: `build-repair` for builds, `test-repair` for tests. It holds no
investigation logic, and the agents do their own reporting.

How it decides what is worth a run: [the pulse listener reference](../../docs/hackbot/platform/pulse-listener.md).

## Run it locally

```bash
export PULSE_USER=... PULSE_PASSWORD=...          # https://pulseguardian.mozilla.org
export HACKBOT_API_URL=https://hackbot-api.../ HACKBOT_API_KEY=...
export WATCHED_REPOS=autoland
export DRY_RUN=true                               # log intended calls, don't POST
uv run --package hackbot-pulse-listener python -m app
```

## Test it

```bash
uv run --package hackbot-pulse-listener pytest services/hackbot-pulse-listener/tests
```

## Deploy it

It is a Cloud Run worker pool, with no HTTP. See `deploy.sh`.
