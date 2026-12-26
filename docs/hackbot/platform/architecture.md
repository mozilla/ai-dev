# Architecture

## The parts

```
   Triggers                Control plane              Execution

   UI            ──┐                             ┌───────────────────────┐
   Bugzilla      ──┤                             │  agent   <──>  broker │
   Phabricator   ──┼──>    hackbot-api    ──>    │  (no keys)     (keys) │
   Slack         ──┤       │  ▲      │           └───────────┬───────────┘
   CI listener   ──┤       │  │      │                       │
   BugBot        ──┘       │  │      │                       ▼
                     database  │      │              results storage
                              └───────┼───────── "run finished"
                                      ▼
                       Bugzilla, Phabricator, Slack, ...
```

- **hackbot-api** is the control plane, and the authority on which agents exist and what
  state their runs are in. It starts runs, records how they end, and applies their actions.
- **Agents** are container images. A run is one execution of an agent's image.
- **hackbot-runtime** is the library inside each agent container. It does what is the same
  for every agent, so that an agent's code is only its own logic.
- **The broker** runs next to an agent that needs to read from a service with a key. It
  holds the key, and offers a few read operations.
- **hackbot-ui** is where people start runs, follow them, and approve actions. It is a client
  of the API, with no state of its own.
- **The CI listener** decides which CI failures are worth a run. It is a client too, and
  holds no logic for investigating them.

## The life of a run

1. **Request.** A trigger asks the API to run an agent with some inputs. The API validates
   them and records the run **before** starting anything, so a run that fails to start is
   still visible.
2. **Deduplication.** A trigger can name its work with a key. The same key for the same
   agent always leads to the same run, so a repeated delivery doesn't start a second one.
3. **Execution.** The runtime prepares what the agent declared, calls it, and saves a
   summary, the log and any changes to the results storage.
4. **Finalization.** The cloud platform reports that the execution ended. The API then
   checks both the execution and the summary. The run succeeded only if **both** say so: a
   crash after a good summary is a failure, and so is a clean exit without one.
5. **Applying.** The actions of a successful run are recorded one by one, then applied or
   held, according to the agent's policy and the request.

## Decisions to know before you change something

**Agents are jobs, not services.** Their work lasts from minutes to hours, and arrives
irregularly. As one-off jobs they are isolated from each other, cost nothing when idle, and
can crash without affecting anything else. The price is that nothing survives a run unless
it is published.

**The summary is the contract between an agent and the platform.** What happens after a run
depends on its summary (status, findings, actions) and on a few files the runtime saves
under fixed names, such as the patch. The API doesn't know what an agent does, so adding one
doesn't touch the life cycle. Keep it that way: if the platform needs to treat an agent
differently, make it a declared policy, not a special case in the code.

**Agents propose, the platform disposes.** An agent records its actions, and the API applies
them later. This is what makes results reviewable, keeps failed runs from leaving half their
changes behind, makes applying safe to retry, and keeps write credentials away from the
model.

**Every run goes through the API.** No trigger starts a container directly. That is why the
run history is complete, and why permissions, deduplication and policy are in one place.

**Delivery can repeat.** Webhooks and events may arrive twice, late or never. Each step can
be repeated without repeating its effect, and a periodic sweep finishes runs whose
completion event was lost. Anything you add to this path needs the same property.

**Triggers are thin.** A trigger decides who is asking, whether they may, and what they are
asking about. Understanding the request is the agent's work.

**Tools don't depend on an AI framework.** A tool is declared once, and adapters present it
to each framework. An agent can change frameworks without its tools being rewritten.

**Local and deployed runs share one path.** The main difference is where results are saved.
What works locally exercises the same code that production does.

**Cloud specifics stay at the edges.** Where and how a container runs is a detail behind a
narrow interface. Agents can run in more than one kind of environment, called **runners**,
for example when they need a larger machine or hardware virtualization. The rest of the life
cycle is the same.

## Who owns what

| What                                                | Where it is defined                                     |
| --------------------------------------------------- | ------------------------------------------------------- |
| What an agent needs to run, including its machine   | The agent's `hackbot.toml`                              |
| Its inputs, and the policy for its actions          | hackbot-api                                             |
| Which version runs in an environment                | The deployment records, written by the release pipeline |
| Accounts, permissions, networks, secrets and topics | mozilla/webservices-infra                               |

For more on each part, see [its page](README.md#where-things-are).
