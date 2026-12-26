# Operating Hackbot

## Environments

| Environment | Purpose                                           | UI                                                         | API                                                                     |
| ----------- | ------------------------------------------------- | ---------------------------------------------------------- | ----------------------------------------------------------------------- |
| Development | Trying branches. Shared: the last deployment wins | [hackbot-dev.allizom.org](https://hackbot-dev.allizom.org) | [api.hackbot-dev.allizom.org](https://api.hackbot-dev.allizom.org/docs) |
| Staging     | The merged state, before it reaches people        | [hackbot.allizom.org](https://hackbot.allizom.org)         | [api.hackbot.allizom.org](https://api.hackbot.allizom.org/docs)         |
| Production  | Real use                                          | [hackbot.moz.tools](https://hackbot.moz.tools)             | [hackbot-api.moz.tools](https://hackbot-api.moz.tools/docs)             |

Development and staging use the matching test instances of Bugzilla, Phabricator and Lando,
so nothing they do reaches the real ones.

They also share one Google Cloud project, `moz-fx-hackbot-nonprod`, where every name ends in
`-dev` or `-stage`. Production has its own, `moz-fx-hackbot-prod`, with no suffix. Everything
runs in `us-west1`.

The infrastructure is defined with Terraform in
[mozilla/webservices-infra](https://github.com/mozilla/webservices-infra/tree/main/hackbot)
(Mozilla only). Its README covers what isn't here: permissions, secrets, networks and setting
up an environment.

## Releasing

| To...                      | Do this                                                     | Then                                                           |
| -------------------------- | ----------------------------------------------------------- | -------------------------------------------------------------- |
| Try a branch               | Push it to `dev/agents/<agent>` or `dev/services/<service>` | It replaces what development runs                              |
| Release an **agent**       | Merge a change to `agents/<agent>/VERSION`                  | It goes to staging, then to production **on its own**          |
| Release a **service**      | Merge a change to `services/<service>/VERSION`              | It goes to staging, then waits for a maintainer to approve it  |
| Release the same one again | Run its [staging trigger][triggers] by hand                 | It is released whatever its version is, and continues as above |

The services are `hackbot-api`, `hackbot-ui` and `bugzilla-proxy`. Merging a change without
bumping a version releases nothing.

[triggers]: https://console.cloud.google.com/cloud-build/triggers;region=us-west1?project=moz-fx-hackbot-nonprod

**To try a branch**, push it to mozilla/ai-dev, not to a fork:

```sh
git push -f upstream HEAD:dev/agents/bug-fix
git push -f upstream HEAD:dev/services/hackbot-api
```

You can add a suffix, such as `dev/agents/bug-fix/my-fix`, so you don't overwrite someone
else's branch. It still deploys to the same place. `dev/agents/all` releases every agent.

**To approve a service**, open the link posted in `#hackbot-alerts` on Slack, or find the
waiting build in [production's build history][prod-builds]. Check it in staging first. Reject
the ones for `bugzilla-proxy`, which isn't in production yet.

[prod-builds]: https://console.cloud.google.com/cloud-build/builds;region=us-west1?project=moz-fx-hackbot-prod

**To release agents by hand**, set `_AGENTS` on the `stage-agents` trigger to their names,
separated by commas. Without it, the trigger releases all of them.

**When a change spans several parts**, release them in the order that keeps each step
working: infrastructure that adds something, then the API, then the agents, then the UI.
Remove things in the reverse order. Don't bump the API and an agent in the same pull request:
the agent would reach production while the API waits for approval.

**When a staging build fails after it wrote the record, don't just retry it.** The retry sees
the version already recorded, releases nothing and passes. Run the staging trigger by hand
instead, which releases whatever the version is.

This is only for staging. A failed build in development or production can be retried.

**The CI listener isn't part of this pipeline.** It isn't in the projects above yet
([#7766](https://github.com/mozilla/ai-dev/issues/7766)), and is deployed by hand with its own
[script](../../../services/hackbot-pulse-listener/deploy.sh).

**The shared libraries** in `libs/` have a `VERSION` too, but changing it
[publishes them to PyPI](../../../.github/workflows/publish-libs.yml). It doesn't release any
agent.

## Rolling back

Rolling back production returns an agent or a service to the version it ran before. Ask for it
by name, then have someone approve the build, as for a service:

```sh
gcloud pubsub topics publish hackbot-rollbacks --project moz-fx-hackbot-prod \
  --message '{"name": "agents/bug-fix"}'
```

Doing it twice goes back two versions. This is only for production. In staging, revert the change
and release it as a new version.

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

| What               | Development               | Staging                      | Production                 |
| ------------------ | ------------------------- | ---------------------------- | -------------------------- |
| Traces             | [hackbot-dev][weave-dev]  | [hackbot-stage][weave-stage] | [hackbot-prod][weave-prod] |
| Logs               | [nonprod][logs-nonprod]   | [nonprod][logs-nonprod]      | [prod][logs-prod]          |
| Agents' jobs       | [nonprod][jobs-nonprod]   | [nonprod][jobs-nonprod]      | [prod][jobs-prod]          |
| Builds             | [nonprod][builds-nonprod] | [nonprod][builds-nonprod]    | [prod][prod-builds]        |
| Deployment records | [dev][records-dev]        | [stage][records-stage]       | [prod][records-prod]       |
| Terraform runs     | [hackbot-dev][stack-dev]  | [hackbot-stage][stack-stage] | [hackbot-prod][stack-prod] |

In [Sentry](https://mozilla.sentry.io/projects/), each service has a project named after it, the
agents share one, and errors are tagged with their environment. Failed builds are posted in
`#hackbot-alerts`.

[weave-dev]: https://wandb.ai/moz-bugbug/hackbot-dev/weave/agents
[weave-stage]: https://wandb.ai/moz-bugbug/hackbot-stage/weave/agents
[weave-prod]: https://wandb.ai/moz-bugbug/hackbot-prod/weave/agents
[logs-nonprod]: https://console.cloud.google.com/logs/query?project=moz-fx-hackbot-nonprod
[logs-prod]: https://console.cloud.google.com/logs/query?project=moz-fx-hackbot-prod
[jobs-nonprod]: https://console.cloud.google.com/run/jobs?project=moz-fx-hackbot-nonprod
[jobs-prod]: https://console.cloud.google.com/run/jobs?project=moz-fx-hackbot-prod
[builds-nonprod]: https://console.cloud.google.com/cloud-build/builds;region=us-west1?project=moz-fx-hackbot-nonprod
[records-dev]: https://console.cloud.google.com/storage/browser/moz-fx-hackbot-nonprod-registry-dev/deployments
[records-stage]: https://console.cloud.google.com/storage/browser/moz-fx-hackbot-nonprod-registry-stage/deployments
[records-prod]: https://console.cloud.google.com/storage/browser/moz-fx-hackbot-prod-registry/deployments
[stack-dev]: https://mozilla.app.spacelift.io/stack/hackbot-dev
[stack-stage]: https://mozilla.app.spacelift.io/stack/hackbot-stage
[stack-prod]: https://mozilla.app.spacelift.io/stack/hackbot-prod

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
