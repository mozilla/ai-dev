# Cloud Batch runners

How a `cloud_batch` runner works, and the contract between webservices-infra, which
provides it, and hackbot-api, which starts jobs on it. For what a runner is, see the
[deployment reference](deployment.md).

A `cloud_batch` runner runs each job on its own VM, discarded after the run. The same two
containers run as Batch runnables: the broker as a background runnable, then the agent.
What follows was measured in hackbot-dev (us-west1, n2-standard-8, December 2026) with an
Android emulator in the agent container.

## What infra provides

Infra provides (the template and job spec per runner, the rest shared):

- An instance template, `hackbot-agent-<agent>--<runner><suffix>`, with the runner's
  `machine_type`, nested virtualization when `nested_virtualization = true`, the subnet
  and no external IP. The stock `batch-debian-12-official` image is enough for `/dev/kvm`;
  custom VM images (`host_image`) aren't supported yet.
- The agent account (`hackbot-agent-job`) as the VM's service account, as on Cloud Run, so
  federation to model providers works unchanged. It gains `roles/logging.logWriter`,
  `roles/batch.agentReporter` and `roles/serviceusage.serviceUsageConsumer` (without it,
  Batch can't send notifications), and read on the image repository: a Batch VM pulls
  images as it, where Cloud Run pulls as its service agent. It already reads the agent's
  and broker's secrets.
- A VPC subnet with Private Google Access, since the VMs get no external IP, and Cloud NAT
  for everything else the containers reach on the internet.
- A Pub/Sub topic for job state changes, which the Batch service agent (created by infra,
  since Google only creates it on first use) can publish to, with a push subscription to
  hackbot-api's `/internal/events/batch-job-state-changed`.
- The runner's **job spec** in the registry bucket, `batch/<agent>--<runner>.json`: a Batch
  `Job` (camelCase JSON, as the API takes it) with everything but the run's own parts:
  - one task group, `taskCount` 1, `maxRetryCount` 0, `maxRunDuration` the runner's
    `timeout_seconds` (`"7200s"`), and `computeResource` the VM's size (Batch's default is
    2 vCPU and 2000 MiB);
  - a `broker` runnable (when the runner has a broker), `background: true`, then an `agent`
    one, each with its shared environment and `secretVariables`, and no image;
  - `--network=host` on both containers (by default each gets its own network namespace,
    and the agent can't reach the broker on localhost), and `--device=/dev/kvm` on the
    agent only with nested virtualization (without it, the container doesn't start and the
    job fails within seconds);
  - `allocationPolicy` naming the instance template and its service account (Batch refuses
    a job whose account differs from the template's), and `logsPolicy` to Cloud Logging;
  - a `JOB_STATE_CHANGED` notification to the topic.
- For hackbot-api's account: `roles/batch.jobsEditor`, `roles/iam.serviceAccountUser` on
  the agent account, and read access to the registry bucket.

## What hackbot-api adds

When it submits a job (see [the API reference](api.md#cloud-batch-runs)), it adds the
images from the agent's deployment record, the run's environment on the `agent` runnable,
and labels. It refuses a run with an input over 100 KiB: each variable becomes a single
`docker run` argument, and Linux refuses longer ones (a 256 KB variable failed in the spike,
and a 4 MB one left the job in SCHEDULED indefinitely). It matches notifications to runs by
job id, since their `JobName` uses the project number.

An agent whose `hackbot.toml` declares a broker waits for it to come up, since Batch starts
the next runnable without waiting for the background one to be ready (about 2 seconds in
the spike).

## Timing

About 2.5 to 3 minutes from submitting the job to the agent running, mostly VM boot
and the image pull (64 seconds for a 5.2 GB image). The Android emulator then boots in
about 40 seconds.

Batch logs the full `docker run` command it builds, with secret and env values; see
[Accepted exposures](#accepted-exposures).

## Accepted exposures

On Cloud Run,
Google's platform collects the containers' output and tracks the execution with its own
identity. On Batch, an agent process on the VM does both, as the VM's service account.

That account is the agent account, `hackbot-agent-job`, the one Cloud Run agents run as,
so the Workload Identity Federation rules for model providers apply unchanged. In an
environment with any `cloud_batch` runner it gains three roles:

- `roles/logging.logWriter`, to ship the containers' output to Cloud Logging.
- `roles/batch.agentReporter`, to report the task's state to Batch.
- `roles/serviceusage.serviceUsageConsumer`, without which Batch can't send the job's
  notifications.

The agent container reaches the VM's metadata server, as it must: the runtime gets its
identity tokens for Workload Identity Federation there. So it can also get an access token
for that account, and use these roles. Because the account is shared, so can every agent
in that environment, Cloud Run ones included. The exposure is accepted:

- A forged log entry can't be an audit log, and a run's completion reaches hackbot-api as
  a Batch notification through Pub/Sub, not through logs, so it can't fake a run ending.
- `serviceUsageConsumer` lets the account call APIs billed to the project; it grants no
  access to any resource.
- `agentReporter` reports task state for the project's Batch jobs. We haven't checked
  whether Batch ties a report to the VM sending it; if it doesn't, an agent could misreport
  another Batch run's task, ending it early or marking it failed. It can't read that run's
  inputs or results.
- The VM serves one run, so escaping the container gains nothing the container doesn't
  already have. Kernel sandboxes (gVisor, microVMs) would not help here, and would get in
  the way of `/dev/kvm`, which the Android emulator needs.

A separate account for Batch VMs would keep these roles away from Cloud Run agents, at the
cost of duplicating every federation rule for it.

The broker's secrets are no different from Cloud Run: there too, the Job's service account
reads them (the platform resolves them with it), and the agent container can get a token
for it from the metadata server. The broker keeps the keys out of the agent's environment
and prompts; it is not a boundary against agent code that goes looking for them.

Batch does add one exposure: its agent logs the full `docker run` command it builds, in
`batch_agent_logs`, with the values of the broker's `secretVariables` and every
environment variable of the run (the signed upload policy included). Anyone who can read
the project's logs can read them. Per-run env is also readable on Cloud Run, from the
execution's overrides. Accepted for now, since only developers can read the logs, and to
be fixed for both runtimes together: for example, the broker reading its secrets from
Secret Manager by name, and per-run values passed outside env.

Possible hardening, not done: a metadata filter in front of the agent container that serves
identity tokens for the audiences the runtime uses and refuses access tokens. That would
take away these roles and the secrets, on Batch, where we own the VM.
