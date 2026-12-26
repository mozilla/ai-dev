# The runtime library

[hackbot-runtime](../../../libs/hackbot-runtime/) runs inside every agent container. It does
what is the same for all agents, so an agent's code is only its own logic. To use it in an
agent, start with [how an agent works](../agents/how-agents-work.md).

## What it does around your code

1. Reads the agent's `hackbot.toml` and prepares what it declares.
2. Waits for the broker, sets up model credentials, and starts tracing.
3. For a chained run, downloads the files of the run it continues.
4. Calls the agent's `main(ctx)`.
5. Saves the log, the source changes and the summary.

A failure while saving one file doesn't stop the others. The summary matters most: without
one, the API treats the run as failed.

## What `ctx` gives you

| You need                        | `ctx` provides                                                              |
| ------------------------------- | --------------------------------------------------------------------------- |
| The source code                 | A checkout, prepared when you ask for it. Its history is shallow by default |
| Firefox                         | The paths needed to build and run it from that checkout                     |
| A model                         | Credentials, ready to use                                                   |
| To propose a change             | The action recorder                                                         |
| To keep a file                  | Publishing, under a name you choose                                         |
| The results of the previous run | A folder with its files, for a chained run                                  |

The full list, with parameters, is in
[context.py](../../../libs/hackbot-runtime/hackbot_runtime/context.py).

Published files have the same names locally and in production. Only the place differs: a
folder on your machine, or cloud storage.

## Source changes

The runtime saves everything that differs from the commit the run started from, whether the
agent committed it or not, including new and binary files. An agent just edits its checkout.

It also prepares what is needed to submit the patch while the checkout still exists. That is
why actions that submit a patch don't take one as a parameter, and why the API never needs a
checkout.

## Recording actions

The actions an agent can record are in
[hackbot_runtime/actions/](../../../libs/hackbot-runtime/hackbot_runtime/actions/), one module
for each service. An agent lists the ones it may use.

- **Hooks** run before an action is recorded. A hook can complete the action, or refuse it
  with an error that the model can act on. This is where an agent enforces its own limits.
- **Some actions are never offered to a model.** Backing out a commit can only be recorded by
  the agent's code.
- **Chaining** is an action too. An agent declares which agents it may start.

## Model credentials

In production no container holds a long-lived model key. The runtime proves the container's
cloud identity to the provider, gets a short-lived token, and keeps it fresh for the whole
run (Workload Identity Federation). Locally it uses the API key from your `.env`. Agent code
is the same in both cases.

Don't set an API key where federation is configured. The key could silently take its place,
so for Anthropic the runtime refuses to start.

## Tracing (Weave)

Every run is traced to [Weave](https://wandb.ai/moz-bugbug/hackbot-prod/weave/agents) with no
work from the agent: each model call and tool call, with its duration and cost. A run is only
traced when it has W&B credentials, and never fails because tracing does. To trace a local
run, set `WANDB_API_KEY` in your `.env`.

Each trace carries the ID of its run, which is how the run's page in the UI links to it.

**Subagents belong to the agent that started them.** They appear inside its trace, labelled
with their name, and not as agents of their own. Their cost is reported once for each turn,
so when several work in the same turn it can't be split between them.
