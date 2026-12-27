# bugzilla-proxy

An authorization proxy for the Bugzilla REST API. It holds the Bugzilla keys, and each run
presents a token saying which bugs it may read.

Why it exists, and how it decides: [the Bugzilla proxy](../../docs/hackbot/platform/bugzilla-proxy.md).
Its settings are in [config.py](bugzilla_proxy/config.py).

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
cd services/bugzilla-proxy
uv run --extra dev pytest
```

`tests/test_scope.py` is the one to read first: it is where the refusals live.
