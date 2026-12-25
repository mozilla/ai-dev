# bugzilla-proxy

An authorization proxy for the Bugzilla REST API. It holds the upstream
credential; callers present a per-run capability token saying what they may
read.

Design and rollout plan: [docs/hackbot/bugzilla-proxy.md](../../docs/hackbot/bugzilla-proxy.md).

## Two keys

The proxy holds two Bugzilla keys and picks one per token, from its scope:

| Scope                                     | Reads with                      |
| ----------------------------------------- | ------------------------------- |
| No grant names a security group           | `BUGZILLA_UNPRIVILEGED_API_KEY` |
| At least one grant names a security group | `BUGZILLA_PRIVILEGED_API_KEY`   |

The unprivileged key belongs to an account in no groups, so for every
public-only scope BMO refuses anything private even if a check in the proxy
were wrong. The proxy's checks apply either way, so a security bug the
unprivileged account happens to see, say because it was cc'd, is still denied.
The key changes one thing about what a request may look like: searching comments
under a private scope, below.

A search can add `public_only=1` to read with the unprivileged key whatever the
scope, and so find public bugs only. It is the proxy's own parameter.

Both keys send `BUGZILLA_EDGE_KEY` as `Mozilla-Edge-Key`, which exempts the
proxy from BMO's edge rate limiting. The proxy does not yet apply a limit of
its own.

## What it does

- Verifies an RS256 capability token minted by hackbot-api, against the public
  certificates Google publishes for hackbot-api's service account. No key material is provisioned or exchanged between the two
  services: the shared configuration is one email address.
- Exposes exactly five bug endpoints, plus `version` for brokers' startup
  probe. Everything else, and every write, is a Bugzilla-shaped 101 "endpoint
  not exposed".
- Decides access per bug from the bug's own fields, fetched with the proxy's
  credential. A bug in a security group is denied unless the token names that
  group, and a bug whose groups it cannot see is denied outright.
- Projects each bug down to the fields the token's tier exposes.
- Accepts only an allowlist of query parameters on the per-bug endpoints,
  refusing anything else, and cuts responses down to what it authorized. BMO
  merges query parameters into the call a path maps to, so `bug/1/comment?ids=2`
  would otherwise return bug 2's comments after checking only bug 1. A comment
  request's `ids` is still supported: each bug in it is authorized first.
- Refuses `comments`, `attachments`, `history` and `description` in search;
  their own endpoints are the only way to read them.
- Refuses to list a bug's attachments with their contents (`data`), which would
  hold every file in memory at once. Each one is streamed from its own endpoint.
- Refuses to search comments and attachments (`longdesc`, `content`,
  `quicksearch` and similar) with the privileged key, unless the scope has
  `private_comment_search`: a match can reveal what a private comment says, even
  on a public bug. The search then needs `public_only=1`, so that leaving out
  private bugs is the caller's choice. Searching by a bug's own fields needs
  neither.
- Drops comments and attachments marked `is_private` (or missing the field)
  unless the grant serving the bug is cleared for private data, and changes to
  such attachments from a bug's history.
- Logs every decision with the run, agent and hackbot-api account behind it.

## What it does not do yet

Phase 0 of the plan. Not implemented: content filtering (`filter_content` other
than `off` is refused rather than silently ignored), full upstream query
rewriting (a public-only scope asks BMO to leave out bugs in security groups,
but anchors are still applied after results arrive, so a search can return
fewer rows than its `limit` even when more matching bugs are in scope), and promotion between tiers.

## Endpoints

| Path                            | Serves                                |
| ------------------------------- | ------------------------------------- |
| `GET /rest/bug`                 | Search, and bulk fetch by `id`        |
| `GET /rest/bug/{id}/comment`    | A bug's comments                      |
| `GET /rest/bug/{id}/history`    | Changes made to a bug                 |
| `GET /rest/bug/{id}/attachment` | A bug's attachments                   |
| `GET /rest/bug/attachment/{id}` | One attachment, authorized by its bug |
| `GET /rest/version`             | BMO's version, for any valid token    |
| `GET /health`                   | Liveness, no token required           |

## Errors

Errors have Bugzilla's shape (`error`, `code`, `message`), so the agents' client
reads them unchanged.

| Code | Status      | Meaning                                                                     |
| ---- | ----------- | --------------------------------------------------------------------------- |
| 101  | 404/405     | Endpoint not exposed, or a write                                            |
| 102  | 401/404     | Token rejected (the message says why), or bug/attachment denied             |
| 103  | 429/502/503 | Bugzilla, or the token issuer's keys, could not be reached; retry           |
| 104  | 400         | The request asks for something the proxy or Bugzilla will not do as written |

Two rules decide which:

- **Refuse, don't adjust.** A request the proxy cannot honour as written is a
  104 saying what to change: a `limit` out of range, an unsupported parameter,
  a credential in the query string, or a field the token cannot return. The
  proxy never quietly caps, drops or rewrites a request.
- **A denial reveals no more than BMO would.** The proxy's credential can see
  more than the caller, so every reason a bug or attachment is unavailable gets
  the same message, naming only what the caller asked for. The reason goes to
  the audit log. Filtering stays silent only where BMO's is: search leaves out
  bugs the caller cannot see, and comment and attachment lists leave out
  private entries.

## Configuration

| Variable                        | Purpose                                                               |
| ------------------------------- | --------------------------------------------------------------------- |
| `BUGZILLA_API_URL`              | Bugzilla REST base URL                                                |
| `BUGZILLA_PRIVILEGED_API_KEY`   | Reads for scopes with a private grant                                 |
| `BUGZILLA_UNPRIVILEGED_API_KEY` | Reads for every other scope; an account in no groups                  |
| `BUGZILLA_EDGE_KEY`             | Sent as `Mozilla-Edge-Key`, exempting the proxy from BMO's rate limit |
| `TOKEN_ISSUER`                  | hackbot-api's service account email, whose certs verify the token     |
| `DECISION_CACHE_TTL_SECONDS`    | How long bug metadata is reused (default 300)                         |
| `MAX_SEARCH_LIMIT`              | Largest `limit` a search may ask for, and its default (500)           |
| `SENTRY_DSN`                    | Where to report errors; unset, they are only logged                   |
| `ENVIRONMENT`                   | Tags those reports (default `development`)                            |

All three keys come from Secret Manager. The two API keys must differ, and the
proxy refuses to start if they do not: the unprivileged key is the backstop
for public-only scopes, so it must not be able to see anything private. Either
may be left unset; a token needing the missing one gets a 503 saying so.

Reports to Sentry leave out the request, local variables and log lines, which
could hold a run's token, its search text or a private bug.

Deployed, `TOKEN_ISSUER` is the whole trust configuration. The certificate URL is
derived from it, so only that account's keys are ever candidates for verifying a
token.

Two values are deliberately **not** configurable, and live as constants in
`bugzilla_proxy/tokens.py` instead:

- `TOKEN_AUDIENCE`, which must match what hackbot-api mints, and which would
  make the token a Google credential if pointed at a Google endpoint.
- `CERTS_URL_TEMPLATE`, which decides whose signatures we accept. Pointing it
  elsewhere would let whoever answers it authenticate as any run.

Neither varies legitimately, so neither is something a deploy can get wrong. The
design doc covers the reasoning under "Why this is not a Google credential".

## Running an agent locally

An agent whose `compose.yml` includes [this one](compose.yml) reads Bugzilla
through a local proxy. `bug-fix` does. Your own `BUGZILLA_API_KEY` goes to the
proxy only, and the proxy limits what the agent can read with it:

```sh
# Every public bug, and nothing private, whatever your key can see.
BUG_ID=1234567 docker compose --env-file .env -f agents/bug-fix/compose.yml up bug-fix-agent --build

# This private bug too, if it is in no security group other than those listed.
BUG_ID=1899123 BUGZILLA_GROUPS=core-security \
  docker compose --env-file .env -f agents/bug-fix/compose.yml up bug-fix-agent --build

# Your own scope, in the token's format.
BUGZILLA_SCOPE='{"grants": [{"tier": "full",
  "anchor": {"groups": ["core-security"], "component": ["Core::DOM"]},
  "endpoints": ["bug", "bug/*/comment"]}]}' \
  BUG_ID=1899123 \
  docker compose --env-file .env -f agents/bug-fix/compose.yml up bug-fix-agent --build
```

The proxy prints its scope when it starts, then every bug it allows or denies:
`docker compose -p bug-fix logs bugzilla-proxy`.

Two things differ from production:

- Your key takes the place of the privileged one, so it is used only when the
  scope opens private bugs. Everything else is read without a key, which sees
  what the unprivileged account would.
- There are no tokens to check. That is why the port is not published, and why
  this is a separate entry point (`bugzilla_proxy.dev`), not a setting.

The proxy limits what an agent reads, not where it goes next. A private bug you
open still reaches the model provider and the run's local artifacts.

## Tests

```bash
uv run --package bugzilla-proxy pytest
```

`tests/test_scope.py` is the one to read first: it is where the refusals live.
