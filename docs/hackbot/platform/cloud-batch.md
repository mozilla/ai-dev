# Cloud Batch runners

Some agents need what Cloud Run can't offer, such as a larger machine, or hardware
virtualization for an Android emulator. They run on Cloud Batch instead: each run gets its own
virtual machine, which is discarded afterwards. The agent and its broker are the same
containers as on Cloud Run.

## What is different

- **It starts more slowly**, by a few minutes, while the machine boots and downloads the
  image.
- **The agent and the broker share the machine**, so they aren't sized separately.
- **Inputs must be small.** An input that is too large could leave a job waiting forever, so
  the API refuses it. Put large data in cloud storage.
- **A run can't be cancelled.** It ends when it finishes, or at its time limit.
- **A long wait for a machine can lose results.** Permission to upload them is given when the
  run is requested, and it expires.

Terraform prepares everything about the job that doesn't change. The API adds what is
specific to the run. See [batch.py](../../../services/hackbot-api/app/batch.py).

## Accepted exposures

These are known, and accepted for now. Reconsider them before giving an agent on Cloud Batch
access to anything sensitive.

- **All agents share one cloud account**, on Cloud Batch and on Cloud Run. Cloud Batch needs
  that account to write logs and report the state of jobs, so any agent could do that too. A
  false log can't make a run look finished, because that is reported another way. We
  haven't confirmed whether an agent could misreport the state of another run's job. It
  couldn't read that run's inputs or results.
- **Secrets appear in the project's logs.** Cloud Batch logs the command that starts each
  container, with its environment, including the broker's keys. Only developers can read those
  logs.

Isolating the container further wouldn't help: the machine serves a single run, so there is
nothing else on it to reach.
