# Deployment

[hackbot-deploy](../../../tools/hackbot-deploy/) is the tool behind every release. The
day-to-day steps are in [operating Hackbot](operations.md). This page explains how it works.

## Who decides what

**Terraform owns the infrastructure. This tool owns which image runs on it.** The two meet in
a **deployment record**: one file for each agent or service in each environment, saying what
should run there.

A deployment only writes the record. Terraform then applies it, and on Cloud Run nothing
changes until that step finishes. Cloud Batch runs take their image straight from the
record. The record keeps its history, which is what makes rollbacks possible.

## An agent's shape

The `[deploy]` table in an agent's `hackbot.toml` declares what it runs on: its size, time
limit, disk, secrets and broker. That is the agent's **shape**. The shape is saved in the
record with the images built for it, so a promotion or a rollback moves both together.

An agent has one or more **runners**, the places it can run. Every agent has a default one,
on Cloud Run. It can add others for what Cloud Run can't offer, such as a larger machine or
hardware virtualization. Those run on [Cloud Batch](cloud-batch.md).

**The time limit is also set in the API.** On Cloud Run, the limit in the agent's registration
replaces the one in `hackbot.toml`, and without one the API uses its own default.

Be careful with changes to a shape that take something away:

| Change                                                       | Effect                                                          |
| ------------------------------------------------------------ | --------------------------------------------------------------- |
| **Adds** something, except a broker                          | Safe. Older images still fit                                    |
| **Removes**, renames or replaces something, or adds a broker | Older images may not fit, and a rollback to them may be refused |

Before you remove something, release code that no longer needs it.

Check a changed table before you merge it, since a bad one blocks the release of **every**
agent:

```sh
uv run --package hackbot-deploy python -m hackbot_deploy info <agent>
```

The fields and their limits are defined in
[schema.py](../../../tools/hackbot-deploy/hackbot_deploy/schema.py), and an unknown field is
an error. Terraform enforces the same limits, so change them in both places.

An agent whose image needs a private repository declares it in a `[build]` table, pinned to a
commit.

## Trying a branch in development

Push it to the branch reserved for the agent or service, in mozilla/ai-dev and not in a fork:

```sh
git push -f upstream HEAD:dev/agents/bug-fix
git push -f upstream HEAD:dev/services/hackbot-api
```

Development is shared, and the last push wins.

## Prod

Production only follows staging. A promotion builds nothing: it copies the staging record, so
production runs exactly what was tested. Agents are promoted automatically, and services wait
for an approval.

To roll back, publish the name of the agent or service to the rollbacks topic, then have
someone approve it. The command is at the top of
[rollback.yaml](../../../infra/hackbot/rollback.yaml). Doing it twice goes back two
versions.

The API's migrations run before its new version is recorded, and a failed migration stops the
deployment. A rollback never migrates. See the [data model](api.md#data-model).
