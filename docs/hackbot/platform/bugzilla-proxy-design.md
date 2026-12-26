# Bugzilla proxy: design and rollout plan

> **Status: built, not deployed.** Phases 1 to 4 are proposed.
> [services/bugzilla-proxy/](../../../services/bugzilla-proxy/) exists and is tested, and
> hackbot-api can mint tokens. `bug-fix` is the first agent wired to it: locally it always
> reads through the proxy, and in production it keeps its own Bugzilla key until
> [the switch](#switching-an-agent-over) is turned on.
> No private bug is reachable in production through any of this: that is phase 3, and it
> depends on the containment work in phase 2. See [Delivery phases](#delivery-phases).

## The problem

Today each agent that needs Bugzilla ships a `broker` sidecar holding a real BMO API key
([trust boundaries](security.md)). That key is a single static credential: every run using a
given agent gets exactly the same access, and the only reason it is safe is that the
account behind it can read nothing confidential.

Several things we want to build need private bugs. A triage or fix agent pointed at a
security bug cannot read it. A security-bug de-duplication agent cannot search the corpus
it would need to search. Widening the broker's key is not an option: it would give every
run of that agent standing access to everything the account can see, with no per-run limit,
no audit trail beyond BMO's own, and no way to revoke one run.

So: a per-run capability instead of a static key.

## Two components, two names

| Name             | Where              | Holds                 | Speaks        |
| ---------------- | ------------------ | --------------------- | ------------- |
| `broker`         | sidecar in the run | the run's scope token | MCP           |
| `bugzilla-proxy` | shared service     | the BMO credential    | Bugzilla REST |

The broker keeps its existing job (hosting the MCP tool server, keeping credentials out of
the agent container) but its credential becomes a short-lived, run-scoped token rather than
a BMO key. The proxy is new: it holds the credential, evaluates what a token is allowed to
see, filters content, and logs every access.

```
hackbot-api ──mint scoped JWT (signed as its own SA)──┐
     │                                       │
     └─ POST /agents/{a}/runs                ▼
             │                     bugzilla-proxy (Cloud Run, IAM-restricted)
             ▼                     holds the BMO credential, verifies the JWT,
   Cloud Run Job task              evaluates scope, filters content, audit-logs
   ┌──────────────────────┐                  │
   │ agent    (no creds)  │                  ▼
   │   ↕ loopback MCP     │              BMO /rest
   │ broker (holds JWT) ──┼──────────────────┘
   └──────────────────────┘   IAM + scope JWT: two independent gates
```

The credential lives in one hardened deployment rather than in every agent task, which
gives one place to revoke, one audit log, and rate limiting that can see enumeration
across runs. The cost is a network hop and a service to operate.

## The token

hackbot-api mints at trigger time and signs through IAM's `signJwt`, as **its own service
account**. The signing key is Google-managed: nothing in either service generates, holds,
exchanges or rotates key material. Google publishes each account's public certificates at a
URL derived from its email, so the proxy's entire trust configuration is one string, the
expected issuer's email, and fetching certs from that account's URL is itself the issuer
binding.

This also needs no new IAM. `signJwt` comes from `roles/iam.serviceAccountTokenCreator`,
which hackbot-api already holds **on itself** for the GCS signed-policy path
([signing URLs](api.md#signing-urls)).

The one constraint it adds: **IAM will not sign a JWT more than 12 hours out**. A token
lives for its run's own execution timeout (an agent's `execution_timeout_seconds`, or the
8 hour default) plus a grace window. An agent whose timeout would need a longer token
cannot be given a `bugzilla_scope`: `AgentSpec` refuses it when the registry is built, so
the service does not start, rather than every run failing at trigger time with an IAM
error that reads like a permissions problem. `dataset-eval`, at 48 hours, is such an agent.

The proxy verifies and holds no per-run state: the token is the entire policy.

```json
{
  "iss": "hackbot-api@<project>.iam.gserviceaccount.com",
  "aud": "hackbot-bugzilla-proxy",
  "sub": "run:<run_id>",
  "jti": "...",
  "exp": "<the run's execution timeout + grace>",
  "agent": "security-dedup",
  "account_id": 42,
  "bugzilla": {
    "read_only": true,
    "confidential": true,
    "grants": [
      {
        "tier": "metadata",
        "anchor": {
          "groups": ["core-security"],
          "product": ["Core", "Firefox"],
          "created_after": "2019-01-01"
        },
        "fields": [
          "id",
          "summary",
          "product",
          "component",
          "status",
          "resolution",
          "dupe_of",
          "keywords",
          "creation_time"
        ],
        "endpoints": ["bug"]
      },
      {
        "tier": "full",
        "anchor": { "static_bugs": [1899123] },
        "endpoints": ["bug", "bug/*/comment"]
      }
    ],
    "promotions_max": 10,
    "attachments": false,
    "private_comment_search": true,
    "filter_content": "llm"
  }
}
```

The scope template lives server-side on `AgentSpec`, beside `auto_apply_actions`, with
per-run substitution of the target bug. **A caller never sends a scope.** That keeps scope
server-determined even as scopes get expressive.

The token travels in `X-Bugzilla-API-Key`, where the agents' client already puts its API
key, so it must stay small enough for a header: broad anchors are fine, long `static_bugs`
lists are not.

### Why this is not a Google credential

Signing as a service account raises a fair question: the token carries hackbot-api's own
signature, so could a run present it to Google and act as hackbot-api? Google accepts a
self-signed service account JWT in two flows, and this token satisfies neither:

| Flow                                      | Google requires                               | This token has                               |
| ----------------------------------------- | --------------------------------------------- | -------------------------------------------- |
| Exchange at `oauth2.googleapis.com/token` | `aud` = that URL, a `scope` claim, `exp` ≤ 1h | `hackbot-bugzilla-proxy`, none, ~8h          |
| Direct call to `SERVICE.googleapis.com`   | `aud` = that API, `sub` == `iss`              | `hackbot-bugzilla-proxy`, `sub` = `run:<id>` |

Four independent mismatches, any one of which is disqualifying. But note what this rests
on: **the claims, not the mechanism.** The signature really is hackbot-api's service
account, so an audience pointing at a Google endpoint would turn a scoped Bugzilla read
token into full impersonation of this service, handed to the least-trusted container in the
system.

Which is why **the audience is a constant in code, not a setting**
(`bugzilla_proxy_token.TOKEN_AUDIENCE`, and `tokens.TOKEN_AUDIENCE` on the other side). Nothing
legitimate varies it, since environments are separated by the signing account, so there is
no deploy-time value to get wrong. Validating a configurable audience would have left the
mistake possible and merely caught it late.

The certificate URL (`tokens.CERTS_URL_TEMPLATE`) is a constant for a sharper version of
the same reason. It decides which signatures the proxy accepts, so pointing it at a host
someone else controls is not a degradation, it is a complete authentication bypass: whoever
answers gets to mint runs. Google's endpoint is fixed, environments differ only in which
account is substituted into it, and
[local runs](#running-an-agent-locally) check no tokens at all.

The audience is a literal duplicated across two packages that cannot import each other, and
so is the scope vocabulary: endpoints, tiers, filter modes and structural rules. The proxy's
tests parse hackbot-api's module and assert that they match, so drift fails in unit tests
rather than at the first real request.

This is the one place the KMS alternative was safer by construction: a key we own is not a
credential Google would ever accept, whatever we put in the payload.

### Delivery

`jobs.py` gains a second `ContainerOverride` targeting the `broker` container, carrying
only the token. That relaxes today's rule that per-execution overrides touch only the
`agent` container, so it needs a guard: the API allowlists exactly which variable names it
may set on `broker`, and the value is minted server-side, never derived from caller input.

The obvious alternative, having the broker fetch its own token using its Google identity
the way [wif.py](../../../libs/hackbot-runtime/hackbot_runtime/wif.py)
does, does not work as stated: **every container in a Cloud Run task shares one service
account**, so the agent container could mint the same token. It becomes viable only with a
one-shot mint endpoint consumed during ordered broker startup, which is where to go if 8
hour token lifetimes become uncomfortable.

### Client side

`hackbot_runtime.bugzilla.bugzilla_client()` returns the ordinary Bugzilla client with the
proxy's URL as the base and the run's token as the key; links still point at Bugzilla. It
never falls back to an API key. Over HTTPS it also sends a Google ID token for the proxy in
`Authorization`, which Cloud Run checks before the proxy sees the request. That identity
belongs to the job's service account, which the agent container shares, so it only lets a
request in: the scoped token is what limits it.

`agent_tools/bugzilla.py` already renders proxy codes 101 (endpoint not exposed) and 102
(access denied) as structured `ToolError`s, so agents already know how to handle a bug
falling outside scope. No tool or context change is needed.

### Switching an agent over

The switch is `BUGZILLA_PROXY_URL` on hackbot-api. While it is unset nothing is minted, and
every broker reads Bugzilla directly with its own key, so agents, hackbot-api and the proxy
can ship in any order and an agent can declare its `bugzilla_scope` early.

Once it is set, each run of an agent with a scope gets the URL and its token together, and
its broker reads through the proxy. Unsetting it switches back. The choice is a temporary
`if` in the broker, on whether the run brought a token, and goes away with the broker's own
key once every run has one.

Before setting it, deploy the proxy with hackbot-api's account as `TOKEN_ISSUER`, and give
the agent jobs' service account `roles/run.invoker` on it.

### Running an agent locally

There is no hackbot-api locally, so there is no token. Compose runs the proxy from
`bugzilla_proxy.dev`, which gives every request one fixed scope and holds the developer's own
key. The broker and the agent never see the key, and by default it reads public bugs only,
whatever the account can see. It is a separate entry point and not a setting, so no
configuration of the deployed service can turn token checks off. See the
[proxy reference](bugzilla-proxy.md#running-an-agent-locally).

## The scope model

Access to private-capable agents is limited to a small allowlist of people who already
have access to all private bugs. That removes the confused-deputy problem: a token can
never hand its holder something they lack.

The scope therefore is **not** an authorization boundary against the requester. It is still
worth keeping tight, for four other reasons:

- **Data minimization.** Every bug the scope admits can reach the model context,
  `summary.json`, GCS and traces. The requester's clearance does not shrink that footprint.
- **Blast radius.** The token sits in a container beside model-directed code for hours.
- **Provably public agents.** A token that structurally cannot express private scope is
  easier to reason about than a policy check.
- **Audit precision.**

### Structural anchors and narrowing filters

Rules divide by whether they say where a grant applies:

| Class             | Fields                                                                      | Role               |
| ----------------- | --------------------------------------------------------------------------- | ------------------ |
| Structural anchor | `static_bugs`, `product`, `component`                                       | may grant          |
| Narrowing filter  | `keywords`, `whiteboard`, `blocks`, `status`, `resolution`, `created_after` | may only intersect |

Every private-scope grant must carry at least one structural anchor, and narrowing filters
may only intersect it, never union into it. Every configured rule must hold: a grant is an
AND across its rules, never an OR, so adding one can only ever shrink what it admits.

A `component` always names its product (`Core::DOM`), because names
like `General` are reused across products. That is also why it can anchor a grant alone.

The point is to keep a grant from being broader than intended, not to defend against people
with `editbugs`. They can only edit private bugs they already see, and could CC anyone on
those. But a narrowing filter alone matches bugs in every product, and routine triage, such
as adding a keyword, would bring bugs into a confidential run without anyone meaning to.

`groups` sits in the anchor on the wire but is not one of these rules. It is a **ceiling**:
a bug in any group the grant does not name is denied, and a public bug matching the other
rules is served whatever it contains. An empty `groups` therefore means public bugs only,
which is what makes private access opt-in rather than opt-out. A bug whose `groups` the
proxy cannot see is denied outright, so the field is added to every upstream request and
stripped again on the way out.

### Field tiers

De-duplication needs summary-level fields across a large corpus and full detail for a
handful of finalists, so a grant carries a tier:

- **metadata**: id, summary, product, component, status, resolution, dupe_of, keywords,
  creation_time. Comment and attachment endpoints denied.
- **full**: everything the endpoints allow.

Three benefits fall out at once. The model context holds many summaries and few full texts.
`filter_content: llm` runs per comment, and the metadata tier serves no comments, so
corpus-wide access costs nothing in model calls. And candidate generation needs no per-bug
comment fetch.

A run may promote a corpus bug to full tier up to `promotions_max` times, each logged. This
grants no new authority, since the bug was already in the corpus; it makes broad reads
deliberate. With multiple proxy instances the counter is per-instance, so this is a soft
limit and an audit signal, not a hard cap.

### Search is the primary path

Under a corpus scope the agent works through `search_bugs`, not `get_bugs`. Post-filtering
results is correct but not sufficient: the proxy must **inject the scope predicate into the
upstream query**, or it pages through BMO to discard most of what it fetches. Post-filtering
remains the authority; query rewriting is what makes it usable.

A scope with a private grant searches with the privileged key, so searching comment text can
match private comments and attachments, including on public bugs. The run never receives that
text, but a match tells it the text is there. That is a permission of its own: without
`private_comment_search` such a scope may search private bugs only by their own fields, such
as the summary. A comment search is refused unless it says `public_only=1`, which runs it
with the unprivileged key: the agent then knows that private bugs are left out, rather than
taking an empty result to mean there is no duplicate. Public scopes need neither, because
the unprivileged account sees nothing private.

Search is also where existence is disclosed, so the audit log records the query and the
returned ids, not only per-bug fetches.

## Who may request private scope

Two allowlists, both in hackbot-api: which agents may ever receive private scope, and which
requesters may trigger them.

This makes requester identity the entire security boundary, and today it does not hold up.
The UI derives the email server-side from the session
([app/api/runs/route.ts](../../../services/hackbot-ui/app/api/runs/route.ts)), but hackbot-api
accepts `X-On-Behalf-Of` as a plain header from any caller holding `X-API-Key`
([routers/runs.py](../../../services/hackbot-api/app/routers/runs.py)), and that key is shared
between the UI, the pulse listener and scripts. Anyone holding it can assert any identity.

So before private access ships: split `X-API-Key` per caller class, let only a UI-class key
assert `X-On-Behalf-Of`, and give automated callers keys that cannot reach private-capable
agents.

The requester allowlist also needs periodic reconciliation against real BMO group
membership, with a named owner, so it does not go stale.

## Containment

Granting the read is the smaller half. Once a run touches a private bug, everything
downstream carries it: `summary.json` and artifacts in GCS, the UI (today any
`@mozilla.com` session sees any run), traces, Cloud Logging, notification emails, and above
all the recorded actions. `slack.post_message`, a public `phabricator.submit_patch` and a
try push are each a direct path from a security bug to a public artifact.

A `confidential` flag is set on the run **at mint time**, since the API has already
resolved the scope before the job starts, and propagates to:

| Surface                                         | Behaviour when confidential |
| ----------------------------------------------- | --------------------------- |
| UI                                              | run and artifacts gated     |
| Tracing                                         | disabled, or scrubbed       |
| `bugzilla.add_comment`                          | `is_private` forced true    |
| `slack.post_message`                            | refused by the applier      |
| `phabricator.submit_patch` to a public revision | refused                     |
| try pushes                                      | blocked                     |

The proxy refuses to serve private data to a token not marked confidential, so the two
cannot drift apart. The agent is also told in its prompt, though that is mitigation, not
enforcement.

## Content filtering

Comments and attachments from untrusted authors can carry prompt injection, so the token
names how to handle them: `off` relays unchanged, `remove` blanks everything from authors
outside a set of trusted groups, and `llm` classifies each piece and blanks only what is
flagged.

`remove` is the cheap default, but it is the wrong one for security bugs, where the
reporter is very often an external researcher: it would blank exactly the content the agent
needs. Private-scoped tokens realistically need `llm`, which adds an Anthropic dependency to
the proxy. Injection risk stays real in both directions: untrusted content flows in, and
confidential content must not flow out.

## Two upstream keys

The proxy holds two BMO keys and picks one per token from its scope. A scope with no grant
naming a security group reads with `BUGZILLA_UNPRIVILEGED_API_KEY`, from an account in no
groups; a scope with at least one such grant reads with `BUGZILLA_PRIVILEGED_API_KEY`,
which will belong to an account in security groups once phase 3 lands.

For every public-only scope, which is every agent today, a read then has to be allowed
twice: by the proxy's checks and by BMO. A bug in the proxy still cannot reach anything
private, and a security bug the unprivileged account can see (because it was cc'd, say) is
still denied by the scope. A scope that mixes a private grant with public ones reads
everything with the privileged key, its public lookups included, behind the same checks.

Each key has its own upstream client and its own decision cache, since the two see
different bugs, and the proxy refuses to start if the keys are the same. Which key reads
changes one thing about what a request may look like: a comment search under a private scope
needs `private_comment_search` or `public_only=1` (see "Search is the primary path").
Otherwise moving an agent between public and private scopes is a change to its template,
nothing on the agent side.

An earlier design had a separate passthrough mode that relayed requests to BMO as-is with
the unprivileged key. It was dropped: it accepted requests the scoped path refuses, relayed
BMO's error codes, which collide with the proxy's (BMO's 101 means "bug does not exist",
the proxy's means "endpoint not exposed"), and once given the same contract its only
difference was the key, which choosing by scope provides for every public-only agent.

Both keys send `Mozilla-Edge-Key`, exempting the proxy from BMO's edge rate limiting. A
per-run limit in the proxy replaces it in a follow-up; until then a runaway agent is
throttled by nothing but its job timeout.

## Deployment

- Cloud Run service, own least-privilege service account, `--no-allow-unauthenticated`.
- `run.invoker` granted only to the agent Job service accounts.
- **Ingress `all`, not `internal`.** Cloud Run _jobs_ egress to the internet by default, so
  `internal` would block them unless every agent job also gets Direct VPC egress with
  all-traffic routing. IAM auth is what restricts callers; Cloud Run's front end rejects
  unauthenticated requests before any of our code runs. VPC-internal is a later hardening
  step, and this is the detail most likely to cost a day if assumed to work out of the box.
- The privileged and unprivileged BMO keys and the edge key in Secret Manager,
  `secretAccessor` to the proxy service account only.
- No signing key to provision: hackbot-api signs as its own service account, and the
  proxy is configured with that account's email as `token_issuer`. The only IAM needed
  is `roles/iam.serviceAccountTokenCreator` on itself, which hackbot-api already has.
- The proxy needs egress to `www.googleapis.com` to fetch the issuer's certificates.

## Delivery phases

**0. Proxy in the path, public scope only. Built.** What landed:

| Piece                                                         | Where                                                                                                |
| ------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| Scope evaluation: anchors, tiers, the group ceiling           | [bugzilla_proxy/scope.py](../../../services/bugzilla-proxy/bugzilla_proxy/scope.py)                  |
| Token verification and the claim shapes it refuses            | [bugzilla_proxy/tokens.py](../../../services/bugzilla-proxy/bugzilla_proxy/tokens.py)                |
| Endpoints, per-bug decisions, errors, audit log               | [bugzilla_proxy/routers/rest.py](../../../services/bugzilla-proxy/bugzilla_proxy/routers/rest.py)    |
| What a request may ask for, and what of the answer it may see | [bugzilla_proxy/params.py](../../../services/bugzilla-proxy/bugzilla_proxy/params.py)                |
| The two upstream keys, their clients and caches               | [bugzilla_proxy/upstream.py](../../../services/bugzilla-proxy/bugzilla_proxy/upstream.py)            |
| Minting, scope templates, the `$bug_id` placeholder           | [hackbot-api/app/bugzilla_proxy_token.py](../../../services/hackbot-api/app/bugzilla_proxy_token.py) |
| The `broker` container override and its allowlist             | [hackbot-api/app/jobs.py](../../../services/hackbot-api/app/jobs.py)                                 |

Hardening that landed after review, each verified against bugzilla.mozilla.org where it
concerns BMO behaviour:

- BMO merges query parameters into the call a path maps to, so `bug/X/comment?ids=Y`,
  `comment_ids` and `bug/attachment/N?ids=B` each reached bugs that were never authorized.
  The per-bug endpoints now accept an allowlist of parameters and refuse the rest,
  authorize every bug in a comment request's `ids`, and return only what they authorized.
- Search refuses `comments`, `attachments`, `history` and `description`, which BMO
  otherwise returns on request and which would bypass their endpoints' checks.
- `is_private` comments and attachments are served only under a grant cleared for private
  data. A public bug can carry them, so this matters as soon as the credential is
  privileged.
- The audit log is configured at import, since the container never calls `main()`.
- A confidential scope refuses to start rather than fall back to the broker's own key when
  no signing key is configured.

The proxy's error policy follows from the same review:

- **Refuse, don't adjust.** A request the proxy cannot honour as written gets a 400 (code 104) saying what to change, rather than being capped, trimmed or rewritten into a
  different question. This covers `limit` out of range, unsupported parameters,
  credentials in the query string, fields a token cannot return, and an out-of-scope bug in
  a comment request's `ids` (which BMO also fails on).
- **A denial reveals no more than BMO would.** Every reason a bug or attachment is
  unavailable (nonexistent, private, outside the anchor, wrong tier, refused upstream) gets
  one message naming only what the caller asked for; an attachment denial never names its
  bug. Silent filtering is kept only where BMO filters silently: search results, and
  private comments and attachments. `tests/test_disclosure.py` pins this down.

Not yet done in this phase, in order:

1. Deploy the Cloud Run service and its IAM: `hackbot/tf/modules/resources/bugzilla-proxy.tf`
   in webservices-infra, to dev and stage only until `bugzilla_proxy_in_prod` is set there.
   The first release to an environment also sets `BUGZILLA_PROXY_URL` on its hackbot-api.
2. Test it against real BMO traffic with a hand-minted token.
3. **Then** [switch `bug-fix` over](#switching-an-agent-over).

Because onboarding is opt-in per agent and minting is skipped entirely when
`BUGZILLA_PROXY_URL` is unset, the rollback at every step is to stop minting rather than to revert code.

Deliberately deferred out of phase 0: content filtering (a token asking for `remove` or
`llm` is refused rather than served unfiltered), full upstream query rewriting (a
public-only scope asks BMO to leave out bugs in security groups, via `bug_group` `isempty`,
but anchors are applied after results arrive, so a search can return fewer rows than its
`limit`; the added condition is an efficiency, never the guard, and a search that would OR
it with its own conditions is refused), and tier promotion.

**1. Trustworthy requester identity.** Split `X-API-Key` per caller class. Small, and
phases 3 and 4 rest on it.

**2. Confidential runs.** The flag and every enforcement point in the table above. The
largest phase, and independent of the proxy, so it can run in parallel with 0 and 1. Done
when a synthetic confidential run demonstrably fails on each path.

**3. Private access, explicit ids.** The `groups` rule with deny by default, the requester
allowlist, the privileged BMO credential, one agent on one pilot group. Done when a token
without a private grant gets a clean 102 the agent handles, and one with a grant succeeds
on a run marked confidential.

**4. Corpus scope.** Structural anchors, field tiers, query rewriting, promotion budget.
This unblocks de-duplication. Done when a bug outside the anchor provably never appears in
search results, and metadata-tier bugs provably cannot yield comments.

`test-repair` reaches Bugzilla through an injected `BUGZILLA_MCP_URL` rather than a broker,
so it needs the same treatment separately.

## Long-lead items

These gate later phases and should start during phase 0:

- The privileged BMO account: which group memberships, who owns it, MozillaSecurity and BMO
  team approval. Longest lead time, gates phase 3.
- Who is on the requester allowlist, and who maintains it.
- Confirmation that Anthropic data handling covers security bug content.
- GCP provisioning: the proxy's own service account and Cloud Run service.
- Booking the security review.

## Open questions

- Is `groups` reliably present and complete on BMO search results? Anchor evaluation depends
  on it, and if a search can return a bug without its groups the proxy must fail closed and
  re-fetch.
- What corpus does de-duplication actually need: all of `core-security` across products, or
  per-product? This sets the footprint.
- Does de-duplication need comment 0 for every candidate? That decides whether two tiers
  suffice or a third is needed.
- Delegated credentials (the proxy using the requester's own BMO credential) are less
  necessary given the allowlist, but retain two advantages: access revokes automatically
  when someone leaves a group, and BMO-side audit attributes reads to a person. Worth a
  sentence to the BMO team rather than a redesign.
