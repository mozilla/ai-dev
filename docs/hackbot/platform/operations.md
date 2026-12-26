# Operating Hackbot

## Environments

| Environment | Purpose                                           |
| ----------- | ------------------------------------------------- |
| Development | Trying branches. Shared: the last deployment wins |
| Staging     | The merged state, before it reaches people        |
| Production  | [hackbot.moz.tools](https://hackbot.moz.tools)    |

Infrastructure is defined in mozilla/webservices-infra and applied by Terraform. The images
are built from this repository.

## Releasing

A release is a change to a `VERSION` file. Merging it builds the image and releases it to
staging. What happens next depends on what it is:

- **Agents** continue to production on their own.
- **Services**, such as the API and the UI, wait for a maintainer to approve the promotion.

A promotion reuses the images that staging ran. Nothing is rebuilt. The pipeline writes down
which version an environment should run, and Terraform makes it so, which means a deployment
isn't finished when the build is, but when Terraform has applied it.

To try a branch in development, push it to the branch name reserved for that agent or
service. The names, the commands and the rules are in the [deployment page](deployment.md).

The CI listener isn't part of this pipeline. It has its own [deployment
script](../../../services/hackbot-pulse-listener/deploy.sh).

**When a change spans several parts**, release them in the order that keeps each step
working: infrastructure that adds something, then the API, then the agents, then the UI.
Remove things in the reverse order. Don't bump the API and an agent in the same pull request:
the agent would reach production while the API waits for approval.

**When a staging build fails after it wrote the record, don't just retry it.** The retry sees
the version already recorded, releases nothing and passes. Run the staging trigger by hand
instead, which releases whatever the version is.

**The shared libraries** in `libs/` have a `VERSION` too, but changing it
[publishes them to PyPI](../../../.github/workflows/publish-libs.yml). It doesn't release any
agent.

## Rolling back

Rolling back production returns an agent or a service to the version it ran before, and
needs an approval. The request and its approval are described in the [deployment
page](deployment.md#prod).

- Rolling back the API **doesn't undo database migrations**. Fix a bad one with a new one.
- Rolling back an agent doesn't undo what it already posted.
- Runs in progress aren't affected by either.

If an agent is misbehaving and the cause isn't its latest version, stop its results from
being applied instead: turn off automatic applying in its registration, and release the API.
To stop its runs from starting, turn off what triggers it.

## Finding out what happened

Start with the run's page in the UI. Then:

| Question                                   | Where to look                                                           |
| ------------------------------------------ | ----------------------------------------------------------------------- |
| What did the agent do, and why?            | `logs/agent.log` in the run's artifacts, then its traces in Weave       |
| Why did the service fail?                  | Sentry, for errors by service and release                               |
| Why didn't the container start, or finish? | The logs of that execution in Google Cloud                              |
| Was a request ignored?                     | The API's logs, and its response to the webhook, which gives the reason |
| Which version is running?                  | The deployment records, and the build history                           |

Each run has one ID, which appears in the UI, the traces and the error reports. How traces
are organized is in the [runtime page](runtime.md#tracing-weave).

## Common situations

**A request started nothing.** Check that the person is allowed to ask, that the bug is
public, and that the revision is linked to a bug. A request that arrives twice returns the
first run, even if that run failed, so ask again in a new comment rather than redelivering
the old one.

**A run seems stuck.** Compare its age with the agent's time limit, which is set in its API
registration. If the execution already ended, its completion event was probably lost, and
the periodic sweep will finish the run.

**A run succeeded but nothing was posted.** Look at its actions. They may be waiting for a
person, because of the agent's policy, a request for review, or because the agent wasn't
sure. If one failed, the page shows the error, and it can be applied again.

**Many agents fail at once.** Suspect something they share: the model provider, Bugzilla or
Phabricator, the source checkout, or credentials. Agents pick up a runtime change only when
they are released, so also check whether the ones that fail were released recently.

**An agent posted something wrong.** Correct it by hand first, since people are reading it.
Then hold its actions, find the run, and turn it into a test case for the agent's owner.
