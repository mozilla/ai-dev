# Overview

Hackbot is Mozilla's platform for running **AI agents that help with engineering work**.
Its agents fix bugs, triage reports, investigate CI failures, reproduce broken sites and
write test plans, working with the systems we already use: Bugzilla, Phabricator, the
Firefox source, CI, TestRail and Slack.

## Choose your guide

| You want to...                                                           | Start here                     |
| ------------------------------------------------------------------------ | ------------------------------ |
| **Use Hackbot**: ask an agent for help, or understand what it did        | [Usage](usage/README.md)       |
| **Build an agent**: create one, or change how an existing one behaves    | [Agents](agents/README.md)     |
| **Work on the platform**: maintain or contribute to what runs the agents | [Platform](platform/README.md) |

Each guide stands on its own and is meant to be read in order the first time.

## The idea in one minute

An **agent** is a program that uses an AI model to do one kind of job. Each time it works,
that is a **run**: it starts with a small set of inputs (often just a bug number),
investigates, reports what it found, and stops.

```mermaid
flowchart LR
  ask["Someone asks,<br/>or something happens"]
  run["An agent investigates<br/>(a run)"]
  apply["Hackbot applies what<br/>it proposed (its actions)"]
  out["Bugzilla, Phabricator,<br/>Slack, ..."]

  ask --> run --> apply --> out
```

The important part is the third step. While it runs, an agent **doesn't comment, submit
or land anything itself**. It records what it would like to do, such as posting a comment
or submitting a patch, and Hackbot does it once the run has succeeded. Depending on the
agent, that happens automatically or after a person approves it.

These words mean the same thing in all three guides:

| Term           | Meaning                                                                    |
| -------------- | -------------------------------------------------------------------------- |
| **Agent**      | A program that does one kind of job with an AI model, such as `bug-fix`    |
| **Run**        | One execution of an agent, from its inputs to its result                   |
| **Findings**   | What the agent concluded, in a structure specific to that agent            |
| **Action**     | A change the agent proposed: a comment, a patch, a message                 |
| **Apply**      | To carry out an action for real                                            |
| **Artifact**   | A file a run leaves behind: a log, a patch, a screenshot                   |
| **Hackbot UI** | Hackbot's web interface, at [hackbot.moz.tools](https://hackbot.moz.tools) |

## Getting help

Ask in the [#ai4dev:mozilla.org](https://matrix.to/#/#ai4dev:mozilla.org) Matrix room, or
[open an issue](https://github.com/mozilla/ai-dev/issues).

## Keeping these docs useful

These docs explain purpose, concepts, responsibilities and workflows: the things that stay
true while the code changes. When you edit them:

- **Write for one reader.** Put a page in the guide of the person who needs it, and link to
  the other guides instead of repeating them.
- **Leave details to the code.** Settings, limits, parameters and step-by-step internals
  belong in docstrings and comments, next to what they describe. Link there.
- **Write down what the code can't say**: why it is this way, what surprises people, and what
  must stay true.
- **Wait until it is settled.** Plans and work in progress belong in issues.
- **Keep READMEs short.** The README of a service, library or tool says what it is, how to
  run it and how to test it. When there is more to say, put it in its page in the
  [platform guide](platform/README.md#where-things-are) and link to it.
  Agents are the exception: the team that owns an agent decides how to document it.
- **Say each thing once.** The [agent catalog](usage/catalog.md) is the only page that lists
  every agent.
- **Update them with the behavior.** A PR that changes how people use Hackbot, build agents
  or operate the platform should update the matching guide. One that changes how a
  component works should update its page.
