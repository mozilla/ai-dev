# Building agents

This guide is for people who want to create a Hackbot agent, or change how an existing one
behaves. You need to be comfortable with Python and Docker. You don't need to know how the
platform is built or have access to its infrastructure to get an agent working locally.

Read in this order:

1. This page: whether you need an agent, and what is your job versus the platform's.
2. [How an agent works](how-agents-work.md): the few concepts everything else uses.
3. [Your first agent](first-agent.md): run one, copy one, make it yours.
4. [Designing a good agent](designing.md): the choices that decide whether people trust it.
5. [Shipping it](shipping.md): from your machine to production, and running it afterwards.

If you haven't used Hackbot yet, read the [usage guide](../usage/README.md) first. Your
agent's users will expect it to behave as described there.

## Do you need an agent?

Check the [catalog](../usage/catalog.md) first. Often the right change is smaller than a new
agent:

| You want to...                                               | Consider                                                    |
| ------------------------------------------------------------ | ----------------------------------------------------------- |
| Cover your team's components with triage                     | Adding your team or component to an existing triage agent   |
| Change what an agent says, checks or refuses                 | Editing its prompts or rules, which are Markdown files      |
| Give an agent a new ability                                  | Adding a [tool or an action](../platform/making-changes.md) |
| Do a job with different inputs, outputs and success criteria | A new agent                                                 |

A good job for an agent has a clear trigger, needs judgment that a script can't provide, and
has a result that someone can check. If a script can do it, write the script.

## Who does what

| You provide                                              | The platform provides                                          |
| -------------------------------------------------------- | -------------------------------------------------------------- |
| What the agent is asked to do: prompts, rules, model     | Starting runs, from the UI, webhooks or automation             |
| Its inputs, and the shape of its findings                | An isolated environment, with the source checkout it asked for |
| Which tools it can use, and which actions it can propose | Shared tools, and carrying out the actions after the run       |
| When a result is good enough to act on without a person  | Holding actions for approval, and showing them for review      |
| Tests, and evidence that it does its job well            | Credentials, logs, traces, artifacts and failure reporting     |

**You own your agent after it ships**: how good its results are, what it costs, and the
feedback people give. Agree on who that is before you start.

## Getting help

Ask in the [Matrix room](../README.md#getting-help), ideally before you write much code. A
maintainer has to help with the first deployment anyway, and can tell you whether something
similar is already being built.
