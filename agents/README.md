# Hackbot agents

Each subdirectory is one self-contained agent: its logic, its image and its local setup live
together, so you can understand one without reading the others.

| You want to...                     | Read                                                                  |
| ---------------------------------- | --------------------------------------------------------------------- |
| Know what each agent does          | [The agents](../docs/hackbot/usage/catalog.md)                        |
| Create or change an agent          | [Building agents](../docs/hackbot/agents/README.md)                   |
| Run one on your machine            | [Your first agent](../docs/hackbot/agents/first-agent.md)             |
| Look up what the runtime offers    | [hackbot-runtime](../docs/hackbot/platform/runtime.md)                |
| Look up the tools an agent can use | [agent-tools](../docs/hackbot/platform/agent-tools.md)                |
| Release an agent                   | [Operating Hackbot](../docs/hackbot/platform/operations.md#releasing) |
| Declare an agent's machine         | [Deployment](../docs/hackbot/platform/deployment.md#an-agents-shape)  |

## What's in an agent folder

```
agents/<name>/
  README.md               # what it does, its inputs, outputs and limits
  VERSION                 # changing this releases the agent
  pyproject.toml          # the package "hackbot-agent-<name>" and its dependencies
  hackbot.toml            # what the platform prepares for it, and where it runs
  Dockerfile              # its image, and the broker's if it has one
  compose.yml             # how to run it locally
  tests/
  hackbot_agents/         # a shared namespace package: never add an __init__.py here
    <name_snake>/
      __init__.py         # empty
      __main__.py         # its inputs, and main(ctx)
      agent.py            # its logic, and its result
      broker.py           # only if it reads from services that need a key
      prompts/, rules/    # its instructions, as Markdown
```

`hackbot_agents` is a [PEP 420](https://peps.python.org/pep-0420/) namespace package. An
`__init__.py` in it makes agents overwrite each other when installed side by side.

## Running an agent locally

Put your keys in a `.env` file at the repo root, as in [your first
agent](../docs/hackbot/agents/first-agent.md#1-set-up). Then run the agent's Compose file
with its inputs, from the repo root:

```sh
BUG_ID=<bug> docker compose --env-file .env \
  -f agents/<name>/compose.yml up <name>-agent --build
```

Each agent's README has its exact command and inputs.

## The root Compose file

Most agents are also included in the root `docker-compose.yml`, so they can run without naming
their own file. Compose checks the required variables of **every** agent it includes, so
running any of them this way needs `BUG_ID` to be set. When you add an agent there, don't
require a variable that the others don't.
