# Trust boundaries

**An agent is the least trusted part of the system.** It follows a model's decisions, over
text that anyone can write: bug reports, review comments, logs, web pages. We assume that,
sooner or later, some of that text will talk it into something. The design limits what that
could achieve.

## The rules

A change that breaks one of these needs a discussion first, not just a review. Known gaps are
pointed out below.

1. **No service API key is handed to an agent**, in its configuration or in its prompts.
2. **An agent doesn't change the outside world while it runs.** It records actions. The one
   exception is `build-repair`, which can push to try when the person starting it asks for that.
3. **Nothing from a failed run is applied automatically**, and automatic applying is opt-in
   for each agent.
4. **The person asking must be allowed to ask.** Knowing that a request is genuine isn't
   enough. Slack doesn't check this yet.
5. **Text from outside is data.** It is passed along marked as such, and never decides who is
   asking, what a run may read, or where a result goes.
6. **When a check can't be made, the answer is no.** This applies to permissions and
   privacy, for example when we can't tell whether a bug is private.

## What an agent can do

| It can                                                             | It can't                                  |
| ------------------------------------------------------------------ | ----------------------------------------- |
| Read from services, through the broker                             | Use a service's API key directly          |
| Call a model, with short-lived credentials                         | Hold a long-lived model key in production |
| Save results for its own run, and read those of a run it continues | Read or change any other run's results    |
| Change its own temporary checkout                                  | Push or land code                         |
| Record that it wants to post a comment                             | Post one                                  |

It does have access to the internet, which its work often requires. So treat **anything an
agent can read as something it could leak**. That is the main reason it only gets public
data.

## The broker

The broker is a second container beside the agent. It holds the keys for services such as
Bugzilla and Phabricator, and offers only read operations. A run's inputs go to the agent
container, so a request can't reconfigure the broker.

Know its limit: the broker keeps keys out of the agent's environment and prompts, but both
containers use the same cloud identity. It protects against a model that is misled or
careless. It **isn't** a hard barrier against hostile code that goes looking for the keys.
That is why those keys must have little access to begin with.

## Private bugs

Hackbot handles public information only. What enforces this is that **the accounts it reads
with must not be able to see restricted bugs**. A needinfo on a private bug is also dropped,
but the other ways to start a run don't check, and rely on the accounts alone.
Results are stored where people at Mozilla can read them, sent to tracing, and sometimes
posted in public. None of those is ready for confidential data.

The [Bugzilla proxy](bugzilla-proxy.md) is the first step towards changing that. It gives a
run its own permission to read, instead of a shared key. So far only `bug-fix` is set up to
use it. Until [the rest is in place](bugzilla-proxy.md#before-agents-can-read-private-bugs),
**don't give an agent access to private data by any other route**.

## Who may start a run

| From            | The request is genuine because             | The person is allowed because                         |
| --------------- | ------------------------------------------ | ----------------------------------------------------- |
| UI              | They signed in with Google                 | They have a `@mozilla.com` account                    |
| Bugzilla        | It carries a shared secret                 | They are in an authorized Bugzilla group              |
| Phabricator     | It is signed                               | They are in an authorized Phabricator project         |
| Slack           | It is signed                               | **Not checked yet**: anyone who can reach the app may |
| Another service | It has a service account or the shared key | The service is trusted to check                       |

Hackbot also ignores its own comments and flags, so it can't answer itself in a loop.

## Who may call the API

A new service should authenticate with its own service account. The UI, the CI listener and
the webhooks still use an older shared key, which is being retired. A service that calls on
behalf of a person says who that is, and the API **trusts it**, so this is a record of who
asked and not a permission check. Don't base an access decision on it.

Events from the cloud platform and webhooks each have their own check. The API is reachable
from the internet, so every route has to verify its caller itself.

## Actions

**Whoever can see a run can apply its actions.** That is anyone who can sign in to the UI, any
service that can call the API, and anyone who can click a button in Slack that does it. So
"waits for a person" means that someone looks first, not that a particular person approves.

An action's content is written by a model, whatever its policy. The handler that applies it
runs with real credentials. Design new actions and agents by these rules:

- **The target of a write must not be the model's free choice** when it matters. Take it from
  the agent's registration or from the request. The repository where a pull request is opened
  works this way.
- **An agent that applies without a person needs its own limits in code**, checked as the
  actions are recorded. `bug-fix` has very few. Don't take it as a model for this.
- **An action with a large effect waits for a person**, even when it comes from an agent we
  trust. Backing out a commit is the example.

## Secrets

Secrets are kept in the cloud's secret store, and each is available only to the parts that
need it. Locally they come from a `.env` file that is never committed. Never put a secret in
an input: inputs are saved with the run, and shown in the UI.

Some known exposures are accepted for now. The ones that concern runs on dedicated virtual
machines are written down in [Cloud Batch runners](cloud-batch.md#accepted-exposures).

## Reporting a problem

If you find a way around any of this, don't open a public issue. Follow
[Mozilla's security policy](https://www.mozilla.org/security/), or contact the maintainers
privately.
