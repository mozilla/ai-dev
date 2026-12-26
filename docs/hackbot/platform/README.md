# The Hackbot platform

This guide is for people who work on the platform itself: the services, the runtime and the
shared libraries that every agent depends on. If you want to create or change one agent, the
[agents guide](../agents/README.md) is the better start.

Read in this order:

1. This page: where things are, and how to get going.
2. [Architecture](architecture.md): the parts, how a run moves through them, and the
   decisions behind them.
3. [Trust boundaries](security.md): what we protect, and how. Read it before changing
   anything that touches credentials, triggers or actions.
4. [Making common changes](making-changes.md): where a change goes, and what else it needs.
5. [Operating Hackbot](operations.md): releasing, rolling back and investigating.

Skim [how an agent works](../agents/how-agents-work.md) as well. It is the contract
the platform has to keep.

## Where things are

Each part has a page with its details. Those pages follow the code and change with it, so
look things up there when you need them.

| Path                                                                          | What it is                                                    | Details                                                                         |
| ----------------------------------------------------------------------------- | ------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| [services/hackbot-api/](../../../services/hackbot-api/)                       | The control plane: starts runs, tracks them, applies actions  | [API](api.md)                                                                   |
| [services/hackbot-ui/](../../../services/hackbot-ui/)                         | The web interface                                             | [UI](ui.md)                                                                     |
| [services/hackbot-pulse-listener/](../../../services/hackbot-pulse-listener/) | Watches CI and asks for repair runs                           | [Pulse listener](pulse-listener.md)                                             |
| [services/bugzilla-proxy/](../../../services/bugzilla-proxy/)                 | Limits what each run can read from Bugzilla. Being rolled out | [Bugzilla proxy](bugzilla-proxy.md), and its [design](bugzilla-proxy-design.md) |
| [libs/hackbot-runtime/](../../../libs/hackbot-runtime/)                       | The library inside every agent container                      | [Runtime](runtime.md)                                                           |
| [libs/agent-tools/](../../../libs/agent-tools/)                               | The tools a model can call                                    | [Agent tools](agent-tools.md)                                                   |
| [libs/hackbot-client/](../../../libs/hackbot-client/)                         | The Python client for starting runs                           | [README](../../../libs/hackbot-client/README.md)                                |
| [agents/](../../../agents/)                                                   | The agents, one folder each                                   | [README](../../../agents/README.md)                                             |
| [tools/hackbot-deploy/](../../../tools/hackbot-deploy/)                       | Releases, promotions and rollbacks                            | [Deployment](deployment.md), and [Cloud Batch runners](cloud-batch.md)          |

Two parts of Hackbot live in other repositories: its infrastructure, in
**mozilla/webservices-infra**, and the rules that start triage agents for bugs, in
[**mozilla/bugbot**](https://github.com/mozilla/bugbot).

## Your first day

1. **Use it.** Start a run from the [UI](https://hackbot.moz.tools), and read its page from
   top to bottom. The [usage guide](../usage/README.md) explains what you see.
2. **Run the UI and the API locally.** You need only Docker, and no credentials. It comes
   with sample runs, and can't affect the real services:

   ```sh
   cd services/hackbot-ui
   docker compose up --build
   ```

   Then sign in at http://localhost:3001. It can't start agents, since there is no cloud
   behind it.

3. **Run an agent locally**, following [your first agent](../agents/first-agent.md).
   That covers the other half: the runtime, the tools and the recorded actions.
4. **Follow one run through the code**, with the [architecture](architecture.md) page open:
   from the request that creates it, to the actions being applied.

## Working in the repository

This is a monorepo with one [uv](https://docs.astral.sh/uv/) workspace, so all the Python
packages share a lock file. A change to a shared library affects every agent that is built
after it.

Each package has its own tests. Run them from its directory:

```sh
cd services/hackbot-api
uv run --extra dev pytest
```

Run `pre-commit run --all-files` before you open a pull request. Small, focused pull
requests are much easier to review, above all when they touch a trust boundary.

If you are looking for something to do, see the
[open issues](https://github.com/mozilla/ai-dev/issues), and ask in
[Matrix](../README.md#getting-help) when something here is unclear. If you had to ask, this
guide has a gap, and filling it is a good first contribution.
