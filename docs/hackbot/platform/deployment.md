# Deployment

How a version gets from this repository to where it runs. For the steps to release, approve or
roll back, see [operating Hackbot](operations.md).

## The path to production

```mermaid
flowchart LR
  branch["Push to a<br/>dev/... branch"]
  version["Merge a<br/>VERSION change"]
  dev["Development"]
  stage["Staging"]
  approval{"Service?"}
  approve["A maintainer<br/>approves"]
  prod["Production"]

  branch -->|build| dev
  version -->|build| stage
  stage -->|same images| approval
  approval -->|yes| approve
  approve --> prod
  approval -->|no, an agent| prod
```

Development and staging build their own images. Production never builds: a promotion copies what
staging runs, so production gets exactly what was tested.

## What happens in a release

1. **Build.** Cloud Build builds the images of whatever has a new version.
2. **Record.** It writes a **deployment record**: one file for each agent or service in each
   environment, saying which images it should run.
3. **Apply.** It starts Terraform, through Spacelift, and waits for it. Terraform reads the
   records and updates what runs.
4. **Promote.** After staging, it asks production to do steps 2 and 3 with the same images.

So **Terraform owns the infrastructure, and the records say which version runs on it**. On Cloud
Run, nothing changes until step 3 finishes. Cloud Batch runs take their images straight from the
record. The record keeps its history, which is what makes rollbacks possible.

If Terraform plans a change that Spacelift won't apply without a confirmation, the build fails and
says so. A maintainer has to look at it in Spacelift.

The API's migrations run between steps 1 and 2, and a failed one stops the release. A rollback
never migrates. See the [data model](api.md#data-model).

| Where                                                                                                                   | What it does                                    |
| ----------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------- |
| [agents/cloudbuild.yaml](../../../agents/cloudbuild.yaml)                                                               | Releases agents to development and staging      |
| `services/<service>/cloudbuild.yaml`                                                                                    | Releases one service to development and staging |
| [infra/hackbot/](../../../infra/hackbot/)                                                                               | Promotes to production, and rolls it back       |
| [tools/hackbot-deploy/](../../../tools/hackbot-deploy/)                                                                 | Makes the decisions, and writes the records     |
| [webservices-infra](https://github.com/mozilla/webservices-infra/tree/main/hackbot/tf/modules/resources) (Mozilla only) | The triggers, and everything the images run on  |

## An agent's shape

The `[deploy]` table in an agent's `hackbot.toml` declares what it runs on: its size, time
limit, disk, secrets and broker. That is the agent's **shape**. It is saved in the record with the
images built for it, so they are released, promoted and rolled back together. Changing it, or
deploying a new agent, needs no change in webservices-infra.

An agent has one or more **runners**, the places it can run. Every agent has a default one,
on Cloud Run. It can add others for what Cloud Run can't offer, such as a larger machine or
hardware virtualization. Those run on [Cloud Batch](cloud-batch.md).

Check a changed table before you merge it, since a bad one blocks the release of **every**
agent:

```sh
uv run --package hackbot-deploy python -m hackbot_deploy info <agent>
```

The fields and their limits are defined in
[schema.py](../../../tools/hackbot-deploy/hackbot_deploy/schema.py), and an unknown field is
an error. Terraform enforces the same limits, so change them in both places. That includes the
secrets an agent can ask for.

An agent whose image needs a private repository declares it in a `[build]` table, pinned to a
commit.

## An agent's definition

The record also has what the API needs to know about the agent, its **definition**:

- its description, from `pyproject.toml`
- its inputs as a JSON Schema, which the build gets by running the image it just built
- its `hackbot.toml`, without `[deploy]`, which is already there as the shape

It moves with the shape: they are released, promoted and rolled back together. The API reads it each
time it needs it, so a new agent or a new input needs no change or release of the API.

A release carries `hackbot.toml` as it is, and the API decides what it means. It applies `[actions]`
and `[bugzilla]`, and ignores the tables that are for the runtime or the build. So a new setting only
has to be added to the API, which has to be running in an environment before an agent there uses it.
Until then, the API refuses to run that agent, rather than ignore a setting that could be there to
hold an action back.

## A service's infrastructure

A service has no shape. What it runs on is written by hand in webservices-infra, so when new code
needs an infrastructure change, apply that change first.

## Adding something new

**An agent** needs nothing in webservices-infra. Give it a `[deploy]` table and a `VERSION` file:
its first release writes its record, and Terraform creates what it runs on from that. It also
needs a [definition](../agents/shipping.md#1-describe-it), or Hackbot can't start it.

**A service** needs both repositories, webservices-infra first:

1. **In webservices-infra**, define its Cloud Run service like the existing ones, and add it to
   `service_builds` with `new = true`, which also creates its release triggers. Once applied, the
   service runs a placeholder image in every environment. The container must have the service's
   name.
2. **Here**, merge the service with a `cloudbuild.yaml`, copied from another service, and a
   `VERSION` file. That releases it like any other version: to staging, then to production once
   approved. Each release replaces the placeholder there. To put it on dev, push a
   `dev/services/<service>` branch.
3. **In webservices-infra**, remove `new = true` once the service is released to every environment.
   From then on, a missing record is an error instead of bringing the placeholder back.

If the service has database migrations, define its migration job in step 1 too, with the same image
and the same permissions as the API's, and add it to `MIGRATIONS` in
[deploy.py](../../../tools/hackbot-deploy/hackbot_deploy/deploy.py) in step 2.
