# The API

[hackbot-api](../../../services/hackbot-api/) is the control plane: the only part that knows
which agents exist (from their [deployment records](deployment.md#an-agents-definition)), and the only one that writes the state of a run. This page covers the
ideas behind it that are hard to see from the code. Its endpoints are listed in the
interactive docs that the running service serves at `/docs`.

## Starting a run

The API records a run **before** it starts anything. That way a run that fails to start is
still visible, a duplicate is turned away before any work is done for it, and no database
transaction is held open while the cloud responds. A crash in between leaves a run that never
started, which the periodic sweep closes.

## Deduplication

The same event often arrives more than once: many tasks fail on one push, a webhook is
delivered again, someone clicks a button twice. So a caller can name the work with a
`dedupe_key`, and one rule covers everything:

> A key belongs to one run of an agent, for good.

- Asking again with the same key returns the first run. That isn't an error.
- The key names the **work**, not the request. If the inputs differ, the first ones win.
- Only the caller knows whether the work may happen again, so that goes in the key. Add the
  date to allow one run a day, or leave the key out to always run.
- A failed run keeps its key too, so a retry needs a new one. Chained agents do this for
  themselves.

## How a run ends

A run succeeds only when the cloud says its execution succeeded **and** its summary says so
too. A crash after writing a good summary is a failure, and so is a clean exit without one.

The end of an execution reaches the API as an event, which says only _which_ run to look at.
The API then asks the cloud for the real status instead of trusting the event. Events can be
repeated or lost, so finishing a run is safe to do twice, and a periodic sweep catches the
ones that were missed.

## Webhooks

Each webhook starts its run through the public API, like any other client, so every run
passes the same validation and deduplication. What a webhook must check is in
[adding a trigger](making-changes.md#adding-a-trigger).

Its dedupe key has to stay the same when the event is delivered again, and change when a
person asks again. An ID that the source gives to the comment or the flag does both.

## Applying actions

The actions of a successful run are saved one by one, then applied or held according to the
agent's policy. Each action keeps its own state, and one that is marked as applied is not
applied again. So a repeated event, or a second click, continues where the last attempt
stopped. If the API stops between applying an action and saving that, the action can be
repeated.

**Actions can refer to each other.** A comment may need the link to a revision that doesn't
exist until it is applied. The agent writes a placeholder, such as
`{{actions.<action_id>.url}}`, and the API fills it in. If it can't, because the first
action failed, the placeholder stays in the text and may be posted that way.

**Related actions are sent together.** Changes to one bug are merged with a comment on it, so
people get one email instead of several. A general comment and inline comments on one
GitHub pull request become one review.

**Comments on a bug carry a hidden link to their run.** The API adds it when it posts the
comment, so a model can't write or change it. Bugzilla shows it as a link in the comment's
header.

**A pull request can only be opened on the repository in the agent's definition**, and can't
change its workflows, since those would run with the repository's secrets. For other actions,
the target comes from what the agent recorded, so only the agent's own checks limit it.

## Data model

The models are in [app/database/models.py](../../../services/hackbot-api/app/database/models.py),
and changes go through [Alembic](../../../services/hackbot-api/alembic/). Migrations **only go
forward**:

- A migration runs while the previous version is still serving, so it has to work with that
  version. Add columns as nullable or with a default, and remove things one release later.
- A rollback never undoes a migration. Fix a bad one with a new one.
- Development is shared. A branch with a new migration moves its database ahead, and other
  branches can't be deployed there until someone downgrades it by hand.

## Running it locally

### What works locally

The local API has no real credentials, so it can't change the real services. Reading runs,
actions and artifacts works. It has no deployment records either, so it knows no agents and
can't start runs, and applying actions fails.

### Sample runs

The local database starts with sample runs. Each folder in
[dev/sample_runs/](../../../services/hackbot-api/dev/sample_runs/) is one. To add your own,
copy the closest. Editing one that is already loaded has no effect until you start again
with an empty database, using `docker compose down -v`.
