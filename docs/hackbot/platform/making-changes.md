# Making common changes

Where a change belongs, and what it needs besides the code. The details of each place are in
its [own page](README.md#where-things-are).

## Where does it go?

| You want to...                                     | Change                                                                                                                |
| -------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| Let agents read something new                      | A tool, in [agent-tools](../../../libs/agent-tools/)                                                                  |
| Let agents change something new                    | An action, in [hackbot-runtime](../../../libs/hackbot-runtime/) **and** [hackbot-api](../../../services/hackbot-api/) |
| Start runs from somewhere new                      | A trigger, in hackbot-api or in a separate client                                                                     |
| Give every agent something it now does for itself  | [hackbot-runtime](../../../libs/hackbot-runtime/)                                                                     |
| Change what happens before or after a run          | [hackbot-api](../../../services/hackbot-api/)                                                                         |
| Show something to people                           | [hackbot-ui](../../../services/hackbot-ui/)                                                                           |
| Change permissions, secrets, networks or schedules | mozilla/webservices-infra                                                                                             |

If only one agent needs it, leave it in that agent. Move it to a shared library when a
second one does.

## Adding a tool

1. Write it in the module for its domain. Its name, description and parameters **are the
   prompt** the model reads, so write them for a reader who knows nothing about your code.
2. Make its failures say what to do differently, since the model can correct itself.
3. Keep its output small. Everything it returns costs money and attention.
4. If it needs a key, serve it from the broker.
5. Allow it in the agents that need it. No agent gets a tool automatically.

A tool must not change anything outside the run. If it does, it is an action.

## Adding an action

An action has two halves, in two packages that are released separately:

1. **Recording**, in the runtime: what the agent calls. It validates and records.
2. **Applying**, in the API: a handler that does it for real, with the real credentials.

Release the API first, all the way to production, and only then the agent. Otherwise an agent
can record actions that nothing knows how to apply.

Design it with these questions:

- **Can it be applied twice?** Applying is retried, so the second time should have no further
  effect, or be detected.
- **Can a person judge it before it happens?** Add a preview to the UI if its content matters.
- **Is it narrow?** Prefer two actions that can't be confused over one with a mode.
- **Who decides the target?** See [trust boundaries](security.md#actions).

## Adding a trigger

First decide where it lives. A webhook that needs a quick decision fits in the API. Anything
that watches a stream, runs on a schedule or needs a lot of context is better as a separate
client, using the [client library](../../../libs/hackbot-client/README.md). For rules based on
the state of bugs, use [BugBot](https://github.com/mozilla/bugbot).

Every trigger needs:

- **Proof** that the request is genuine.
- **A permission check** on the person, when there is one.
- **A key** that stays the same when the same request arrives again.
- **Protection from loops**, so that Hackbot's own output can't start it.
- **A way to answer** where the person asked. If it ignores a request, it should log why.

Update [asking Hackbot for help](../usage/starting-runs.md) in the same pull request.

> **In progress:** the API can receive `@hackbot` mentions from GitHub pull requests, but no
> agent accepts them yet. They aren't in the usage guide for that reason.

## Changing the runtime

The runtime is built into every agent's image, so agents pick up a change **when they are
next released**, not all at once. For a while, the API has to work with agents built on both
the old and the new version. Add before you remove, and keep the summary and the
names of the saved files compatible.

## Changing the database

Migrations run before the new version of the API starts, while the old version is still
serving. They only go forward: rolling back the API doesn't undo them. So each one must work
with the version before it. Add a column in one release, and remove the old one in a later
release. See the [data model](api.md#data-model).

## Changing an agent's infrastructure

An agent declares its machine in `hackbot.toml`, and the [deployment tool](deployment.md)
explains what is allowed. The change ships with the agent's next release, in the same step as its
code. Before removing or renaming a runner, make sure nothing still asks for it.

## Reviewing a change

Besides correctness, look for:

- A new way for outside text to influence who, what or where.
- A new secret, or an existing one reaching a new place.
- A step that would misbehave if it ran twice.
- A special case for one agent in shared code.
- Behavior that changed while the docs didn't.
