# bugzilla-proxy

An authorization proxy for the Bugzilla REST API. It holds the Bugzilla keys, and each run
presents a token saying which bugs it may read.

- What it does, its endpoints, errors and configuration:
  [the proxy reference](../../docs/hackbot/platform/bugzilla-proxy.md).
- Why it exists, and the rollout plan: [the design](../../docs/hackbot/platform/bugzilla-proxy-design.md).

## Running an agent locally

It starts with any agent whose `compose.yml` includes [this one](compose.yml), such as
`bug-fix`:

```sh
BUG_ID=1234567 docker compose --env-file .env -f agents/bug-fix/compose.yml up bug-fix-agent --build
```

By default it serves public bugs only. To
[allow a private one](../../docs/hackbot/platform/bugzilla-proxy.md#running-an-agent-locally), widen its scope.

## Test it

```bash
uv run --package bugzilla-proxy pytest
```

`tests/test_scope.py` is the one to read first: it is where the refusals live.
