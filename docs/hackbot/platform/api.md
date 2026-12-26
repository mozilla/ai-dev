# How hackbot-api works

Implementation notes for people changing this service. For what Hackbot is and how
its parts fit together, start with the
[platform guide](README.md). For running the service on
your machine, see [below](#running-it-locally).

The API is the control plane: the only component that knows the agent catalog, and the
only writer of run state. Its endpoints, with their parameters, are listed in the
interactive API docs that the running service serves at `/docs`.

## Callers

A caller of the public endpoints authenticates as a **service account**, with a Google
ID token whose account is on the API's allowlist, or with the older shared API key in
`X-API-Key`. New callers should use the
[client library](../../../libs/hackbot-client/README.md) and a service account: API key
authentication is going away.

The person behind a request is named separately, in the `Hackbot-Requester` header (an
identity provider and their stable ID there), and where it came from in
`Hackbot-Source`. The caller is a trusted service, so both are attribution, not
authentication. `X-On-Behalf-Of` is the older form of the same thing, an email only.

Webhooks and event pushes have authentication of their own, covered in
[trust boundaries](security.md#who-may-call-the-api).

## Inputs every agent has

`require_review` defaults to `false`. When set, all of the run's actions stay pending for
manual approval, including action types the agent lists in `always_apply_actions`. The
value is stored with the run inputs so it remains available at completion, but it is not
forwarded to the agent. Retriggers preserve it because they reuse the original inputs.

`runner` picks where the run executes: one of the runners in the agent's `[deploy]` table
(`hackbot.toml`). It defaults to `default`, which every agent has and which runs on the
agent's own Cloud Run Job. Any other runner is looked up in the shape of the agent's
deployment record. A runner the agent doesn't have is refused with a 422 before any run is
created, so the request can be corrected and sent again under the same `dedupe_key`. The
agent gets the value as `HACKBOT_RUNNER` (`HackbotContext.runner`), not as an input. A key
belongs to one run whatever its runner: a caller that wants a run per runner puts the
runner in the key.

## Creating a run

```
validate payload against the agent's input schema  ── 422 on mismatch
look up a non-default runner in the agent's record   ── 422 if it isn't there
   (Batch: its job spec, and every input under 100 KiB ── 503 / 422)
insert Run(status=pending) and commit              ── the key is now claimed
   ...unless the unique index rejects it           ── 200 + the run that won
mint a V4 signed POST policy scoped to runs/<run_id>/
trigger a Cloud Run Job execution with env overrides on the `agent` container
   (Batch: submit the runner's job, filled in for the run)
store execution_name
```

Env overrides are the run id, the results bucket/prefix/policy, and the inputs mapped from
the schema. If the policy or the trigger fails the run is marked `failed` with the reason and
the caller gets a 502. A run row always exists, so a failed start is visible rather than
lost.

The insert comes **first**, so a duplicate is turned away before anything is prepared for
it, and it **commits** before the dispatch, so no transaction is held open across a call to
Cloud Run (the pool is 5 plus 5 overflow) and the row survives a crash mid-dispatch. Neither
is what makes deduplication correct, the unique index is. The cost is that a crash in between
leaves a pending run with no execution, which the stale-run sweep finalizes.

### Cloud Batch runs

A run on a `cloud_batch` runner is one Cloud Batch job, `run-<run_id>`, whose name is the
run's `execution_name`. Terraform writes the static part of each Batch runner's job to the
registry, `batch/<agent>--<runner>.json`: the VM (instance template and service account),
the `broker` and `agent` runnables with their shared environment and secrets, the run time
and the state-change notifications. The API adds the images the agent is deployed with
(`deployments/agents/<agent>.json`), the run's environment on the `agent` runnable only,
and `run_id`, `agent` and `runner` labels.

The record's images are the ones Terraform puts on the agent's Cloud Run Jobs, built for
the shape in the same record. A record from before records carried a shape is read with
the runners in `applied.json` instead; an agent with no record has no runners to start.

Batch passes each environment variable to `docker run` as one argument, which Linux caps at
128 KiB, and a job over it can stay queued without ever failing. So a run whose inputs have
a variable over 100 KiB is refused with a 422 before it exists; large inputs belong in GCS.
The signed upload policy covers the job's run time plus `batch_queue_allowance_seconds`
(10 minutes), the time a job can wait for its VM and image. Cancelling a Batch run is not
supported; it ends at its run time.

Known limit: nothing holds a job to that allowance. A job that waits longer for a VM (when
the region is out of quota, say) still runs its full time, so its last uploads can fail
once the policy expires, and the run ends without its summary. A VM usually comes in 2.5 to
3 minutes. The fix is to delete a job that hasn't finished by the run's deadline, which
needs the same support as cancelling, or to give the agent a fresh policy when it starts.

## Deduplication

External triggers fan out: 20 build tasks fail on one push, Phabricator retries a delivery,
a Slack button gets clicked twice. A caller **gives the work a key** with `?dedupe_key=`,
scoped to the agent, and the rule is the whole design:

> a key belongs to one run, for good.

A new run answers `201`. A request whose key another run already holds answers `200` with
that run, which is not an error and needs no handling; `GET /runs?dedupe_key=…` finds it
again later. The key is coalescing rather than a request fingerprint: requests sharing one
may carry different inputs, and the first to arrive is the one that runs.

Recurrence lives in the key, since only the caller knows whether the work may happen again:

| Intent                             | Key                                      |
| ---------------------------------- | ---------------------------------------- |
| Investigate this push exactly once | `push:<project>:<revision>`              |
| ...but let tomorrow try again      | `push:<project>:<revision>:<YYYY-MM-DD>` |
| Handle this delivery exactly once  | `phab-txn:<phid>`, `ni<flag-id>`         |
| Let this button be pressed once    | `frontend-triage-run:<run-id>`           |
| Always run                         | (omit the parameter)                     |

A run keeps its key whatever becomes of it, a failed dispatch included, so a repeated
trigger gets the failure rather than a silent retry. A transient error therefore spends that
key: key the work differently, or run unkeyed.

## Run states

```
pending ──> running ──> succeeded
                   └──> failed
                   └──> timed_out
```

Terminal status is decided in `finalize_run` from the **execution status** and the
**`summary.json`** together:

| Execution     | `summary.json`   | Result                                |
| ------------- | ---------------- | ------------------------------------- |
| cancelled     | any              | `timed_out`                           |
| any           | missing          | `failed`                              |
| any           | `status != "ok"` | `failed`                              |
| not succeeded | `status == "ok"` | `failed` (exited non-zero despite ok) |
| succeeded     | `status == "ok"` | `succeeded`                           |

Requiring both to agree is deliberate: an OOM kill after a clean `summary.json` write, or a
crash before writing one, both land as failures rather than false successes.

## Completion detection

`GET /runs/{run_id}` is a plain database read. Completion is detected **out of band**:

```
Cloud Run Job execution completes
  → Cloud Logging sink on the `system_event` completion audit log
  → Pub/Sub push
  → POST /internal/events/agent-run-finished
  → finalize_run
```

The completion log fires for success and failure alike, including OOM and crash. The route
only has to identify _which_ run finished: `finalize_run` re-queries the authoritative
execution status rather than trusting the payload. Correlation is on `execution_name`, with
a suffix match as a fallback so a v1/v2 resource-name prefix mismatch doesn't break it.

A Cloud Batch run reports through its job's notifications instead:

```
Cloud Batch job changes state (queued, running, succeeded, failed)
  → JOB_STATE_CHANGED notification on the runner's Pub/Sub topic
  → Pub/Sub push
  → POST /internal/events/batch-job-state-changed
  → finalize_run
```

The job's name is in the message's `JobName` attribute, with the project number where the
run stored the project id; the suffix match on the job id absorbs that. `finalize_run` asks
Batch for the job's state (it tells a Batch job from a Cloud Run execution by its name), so
a queued job stays pending, the stale-run sweep included, and a started one moves to
running.

`finalize_run` is idempotent via `finalized_at`, because push delivery is at-least-once. It
reads `summary.json`, lists the artifacts, sets the terminal state, and publishes
`run.completed`.

## Events

One topic per domain, `<domain>-events` (`agent-run-events` today). Events carry routing
keys as Pub/Sub **attributes** (`event_type`, `agent`, `status`) because subscription
filters can only match attributes, never the body; the JSON body carries the fuller
payload.

Publishing is best-effort and never raises: the `Run` row is durably committed first, so a
lost publish means a delayed downstream reaction, not lost primary state.

`run.completed` currently drives one consumer, `apply-run-actions`. Additional consumers
(notifications, outbound webhooks) get their **own route** named after their own job, and a
new event domain gets its own topic rather than overloading this one, keeping IAM,
retention and schema separable.

## Webhooks

Every receiver triggers its run over the public API (a loopback call while co-located)
rather than calling the database and job internals directly, so it can be split into its
own service later.

Each one also runs the same checks: the delivery is authentic, the bot isn't answering
itself, the person is allowed to start a run, and the delivery has a dedupe key that is
stable across retries. Comment text is passed to the agent as data; the agent's prompts
frame it, not the receiver.

### Phabricator: `@hackbot` mentions

The payload carries only PHIDs, so the receiver calls Conduit to fetch the triggering
transactions, find the mention, and resolve the revision to a revision id plus Bugzilla bug
id. A revision with no bug id is skipped, because the agent needs one. The mention goes to
the agent that filed the revision if that agent supports follow-ups, and to `bug-fix`
otherwise.

- **Authorization**: the author must belong to the configured Phabricator project.
  Membership is cached with a short TTL. An unknown author triggers one refresh, so new
  members take effect promptly, then a cooldown, so unauthorized deliveries don't cause a
  Conduit call each.
- **Dedupe**: one delivery is one submission. Its smallest mentioning comment transaction
  PHID is the key, which makes it independent of transaction order.
- One review can leave several inline comments, each its own transaction. All qualifying
  ones are combined into one run. Quoted lines don't count as mentions.

### Bugzilla: `needinfo?` requests

BMO's payload carries the full bug and the change set, so no callback is needed to detect
a request. The routing key is deliberately not checked, because one update may change
several fields at once.

- **Private bugs are never processed.** The check is `is_private is not False`, so a
  missing or non-boolean value fails closed.
- **Dedupe** is by the needinfo flag id, which is globally unique, so a later needinfo on
  the same bug still triggers.
- **Latest flag wins.** BMO orders flags by id, so the last matching one is the newly
  requested one.
- The flag is cleared by a recorded action once the run produces at least one other
  action. A run that records nothing leaves the flag standing.

### Slack

Slack sends every event to one route, handled by Bolt. A mention of the app starts a
`bug-fix` run for the bug its thread names last. A button on one of Hackbot's own messages
starts the run described in the button's value, and can first apply the actions of the run
that posted it.

Bolt verifies the signature and the timestamp. That proves the delivery came from the Slack
app. There is no check yet on _who_ clicked or mentioned.

### GitHub

The receiver accepts `@hackbot` mentions on open pull requests from people with a write
role on the repository. **It can't start a run yet**: it sends pull request inputs that no
agent's input schema accepts.

## Applying actions

Triggered by the `run.completed` event, on a subscription filtered to **succeeded** runs.

1. **Record rows.** Every entry in `summary.json`'s `actions` is upserted as a
   `run_actions` row (`pending`), keyed `(run_id, idx)`. This happens for _all_ succeeded
   runs, whether or not the agent auto-applies, so the UI can always show and apply them.
2. **Apply, if opted in.** With `auto_apply_actions=True` on the agent's registry entry,
   pending rows are applied immediately, once any agent-specific consent check passes.
   Otherwise they wait for a human to click apply. The agent's `always_apply_actions`
   and `never_apply_actions` override this per action type. `require_review=true` on
   the run holds every action, including `always_apply_actions`.
3. **Dispatch.** Each row's `type` selects a handler from hackbot-api's registry. The
   handler gets the params and an `ApplyContext`, which can `download_artifact(key)`
   without knowing GCS is behind it.
4. **Stamp.** The row records `applied` or `failed`, its result, and its error. Only a real
   success sets `applied_at`.

Rows are committed one action at a time, and an `applied` row is never reapplied, so a
retried event or a repeated manual apply-all is safe and resumes where it stopped.

Actions from a run that is not `succeeded` are never applied. The subscription filters
them out and the applier checks again, because acting on a run that never reached a
verified-good state is not wanted even if it recorded something before erroring.

### Cross-action references

An action's result often isn't known until it's applied: a Phabricator revision has no URL
until it exists. So a later action can reference an earlier one's result by the action ID
returned when it was recorded:

```
submit_patch(...)  # -> "Recorded phabricator.submit_patch (ID: 1a2b3c)."
add_comment(text="Patch up for review: {{actions.1a2b3c.url}}")
```

A new bug works the same way, through its `bug_id`:

```
create_bug(...)  # -> "Recorded bugzilla.create_bug (ID: 4d5e6f)."
add_comment(revision_id=..., text="Filed bug {{actions.4d5e6f.bug_id}}")
```

`{{actions.<action_id>.<field>}}` is substituted at apply time, recursively through params.
Resolution draws on rows already `applied` in earlier passes as well as this one, so a
later manual apply can still reference an earlier action's result.

An unresolvable placeholder is **left as-is and logged**, rather than raising. The action
then fails with an error a human can read, instead of silently posting mangled text.

### Bugzilla coalescing

Same-bug field changes are merged with the closest comment into a single
`PUT /bug/{id}`, so Bugzilla applies them as one transaction: one bugmail and one history
entry, instead of a burst. Other comments on that bug still apply separately. A group is
applied at its last member's index, once every earlier dependency has resolved, and any
group with a member another pending action references is excluded (that action could run
before the group is applied).

### GitHub review grouping

When general and inline comments for the same GitHub PR are pending in the same
apply pass, they are submitted together as one review. General comment text and
existing review summaries are joined with blank lines in action order. General
comments without inline comments still post to the PR conversation.

Only actions selected for that apply pass are grouped. Already-applied actions
are skipped, and groups containing an action referenced by another pending
action are excluded. Each grouped action retains its own status; general
comments return the review URL as their `comment_url`.

### Chaining agents

`agents.start_run` starts the named agent with `{"parent_run_id": <this run>}`, plus
`bug_id` when the action recorded one. An agent that accepts a parent declares a
`parent_run_id` input; the API then checks that the parent exists and has succeeded, and
passes signed download URLs for its artifacts. The parent's run id is part of the child's
dedupe key, so a redelivered event cannot start it twice. If the child has failed, the
handler tries again with a key derived from the failed run, up to a fixed number of times.

### The front matter on Bugzilla comments

When hackbot-api posts a Bugzilla comment, it puts a front matter block at the top that
links the comment to its run:

```text
---
hackbot:
  run: <run ID>
  action: <RunAction row ID>
  agent: <agent name>
  url: https://hackbot.moz.tools/runs/<run ID>
---
```

BMO's Hackbot extension hides the block from readers, bugmail, webhooks and Pulse, and shows
the agent and a link to the run in the comment header instead. REST `raw_text` keeps it.
The block is added at apply time, not recorded, so a model can't write or change it and the
Hackbot UI and Slack never show it. BMO only reads `run`, `action` and `agent` when they are
identifiers, which run IDs, row IDs and registered agent names always are. When field
updates are merged with a comment, `action` is the ID of the row the comment came from.
Agent text posted without the block (attachment comments and new-bug descriptions) is moved
down a line when it starts with a rule, so BMO doesn't read a block the model wrote as the
comment's metadata.

### Opening GitHub pull requests

`github.submit_patch` is the GitHub counterpart of `phabricator.submit_patch`, for an agent
whose `[source].repo_url` is on GitHub. hackbot-api has no checkout to apply a patch in, so
`publish_changes` also captures the run's changes, squashed into one commit as for
Phabricator, as `changes/github_commit.json`: each changed file with its new contents. If
that fails, the run fails. The handler creates the commit through GitHub's Git Data API, with
the pull request's title and body as its message, on a `hackbot/<run_id>` branch of the
repository. It then opens a draft pull request against the default branch, with the GitHub
App's credentials (so the App must be installed on that repository, with `contents: write`
and `pull_requests: write`). The App is the commit's author and committer, and signs it.
Retrying reuses the branch and any pull request already open from it.

The artifact is written by the agent, so it never decides where hackbot writes. The target
is the agent's `github_repository` in `AGENT_REGISTRY`, an `owner/repo` that must match its
`[source].repo_url`. An agent without one can't submit, and an artifact naming any other
repository is refused before credentials are minted. A run that changes files under
`.github/workflows/` is also refused. The branch is pushed to the repository itself, not a
fork, so its pull request's workflows would run with that repository's secrets.

### Backing out commits

The `repo.backout` handler has Lando revert `commits` (newest first) through its headless
API, as one revert per commit pushed together or not at all. Lando only backs out commits
landed in the last 24 hours. The account behind `LANDO_ACCESS_TOKEN` needs
`main.can_revert_commits`, on a repo in Lando's `REVERT_ALLOWED_REPOS`.

`failed_task_type` and `failed_test_path` name the failure the commits caused. Lando
validates them and builds the reason in each revert's subject from its own template; no
free text reaches the commit message.

## Data model

Defined in [app/database/models.py](../../../services/hackbot-api/app/database/models.py); schema changes go through
[Alembic](../../../services/hackbot-api/alembic/). The two central tables are `runs` and `run_actions`. `accounts` holds
the people who start runs, one row per person per identity provider, and two more tables
hold their feedback.

Every API deploy runs `alembic upgrade head` first, with the new image, from a
Cloud Run Job (`hackbot-api-migrate`), and rolls the new code out only if it
succeeds. Migrations are **forward only**:

- A migration runs while the previous release still serves, so it must work
  with that release's code: add columns nullable or with a default, and drop
  things a release later.
- A rollback swaps the image back and never downgrades; the `downgrade()`s drop
  columns and tables, so running one loses data. Fix a bad migration with a
  new one. A deliberate downgrade is a manual, break-glass step (see
  webservices-infra `hackbot/README.md`, Deploys).
- dev is shared: a branch deployed with a new migration moves dev's database
  ahead, and other branches' deploys then fail until dev is downgraded by hand.

**`runs`** is the system of record for a run: its inputs, execution name, summary,
artifacts and terminal state. Listing orders by `created_at desc, run_id desc` rather than
timestamp alone, so offset paging stays stable when two runs share a timestamp.
`dedupe_key` carries one index, `uq_runs_dedupe_key` over `(dedupe_key, agent)`, **unique**:

- **Unique**, because a key names one run for good, so the index is the decision about a
  duplicate trigger rather than a check on one. Runs without a key are unconstrained, since
  Postgres treats each NULL as distinct.
- **`dedupe_key` first**, so the same index answers `GET /runs?dedupe_key=…`, which carries
  no agent. The reverse order would constrain exactly the same thing but only serve lookups
  that name the agent.

**`run_actions`** holds one row per entry in a run's `summary.json` actions, unique on
`(run_id, idx)`, carrying that action's apply state. That uniqueness is what makes replays
idempotent.

## Signing URLs

On Cloud Run the API has no private key to sign with (the metadata server gives tokens
only), so it wraps its own credentials with `impersonated_credentials` targeting itself,
delegating `sign_bytes` to the IAM `signBlob` API. This is why its service account needs
`roles/iam.serviceAccountTokenCreator` **on itself**. To sign from your machine, use
`gcloud auth application-default login --impersonate-service-account=<sa>`.

## Running it locally

The [README](../../../services/hackbot-api/README.md) has the commands.

### What works locally

Nothing here can change the real services: every credential is a placeholder, and
Bugzilla and Phabricator also point to a dead address. A `.env` file is not read.
So:

- Reading runs, actions and the sample artifacts works.
- Triggering a run records it, but it fails to start, as there is no Google Cloud
  to run it on.
- Applying a run's actions marks them as failed.

Two things differ from production:

- `DB_HOST` makes the API connect straight to that Postgres host. Without it, the
  API uses the Cloud SQL connector.
- The API is served from `dev/main.py`, which wraps the real app to serve the
  sample runs' artifacts from disk instead of Google Cloud Storage. `dev/` is not
  part of the production image.

### Sample runs

On every start, `dev/seed.py` adds the runs in `dev/sample_runs/` that are not in
the database yet. Each directory is one run:

- `run.json` describes it:

  | Field          | Purpose                                                                                                                 |
  | -------------- | ----------------------------------------------------------------------------------------------------------------------- |
  | `run_id`       | A unique UUID. The UI shows its first characters                                                                        |
  | `agent`        | An agent name from `app/agents.py`                                                                                      |
  | `status`       | A run status, such as `succeeded`                                                                                       |
  | `minutes_ago`  | How long before seeding the run was created                                                                             |
  | `inputs`       | The agent's inputs, checked against its input schema                                                                    |
  | `requested_by` | Optional email. Without it, the run shows as automation                                                                 |
  | `findings`     | Optional. What the agent reported                                                                                       |
  | `actions`      | Optional. Each has a `type`, `params` and `status`, and can have a `result` or `error`. Needs `findings`, even if empty |
  | `error`        | Optional. Why the run failed                                                                                            |

- `artifacts/` holds the run's artifacts, if any, under the names they are listed
  by. Avoid `.log` files, as the repository's `.gitignore` skips them.

Runs already in the database are not updated. After editing a sample, start over
with an empty database, which also deletes any runs you created:

```bash
docker compose down -v
docker compose up
```

The UI's Compose file has a database of its own, so run these from the directory
you started the stack in.
