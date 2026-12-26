# The Bugzilla proxy

> **Status:** being rolled out, for public bugs only. Agents can't read private bugs through
> it yet.

The [Bugzilla proxy](../../../services/bugzilla-proxy/) stands between agents and Bugzilla. It
gives each run its own narrow, temporary permission to read.

## Why it exists

Without it, each broker holds a real Bugzilla key. Every run then has the same access, for as
long as the key is valid, and the only thing that makes this safe is that the key can't see
anything private. Some useful agents would need private bugs. Giving their key more access
would open everything that key can see to every run.

With the proxy, the keys stay in one service. Each run gets a **token** that says what it may
read, and that expires with the run. Access can be limited, recorded and revoked in one place.

## The scope

A token's scope is set by the agent's registration in the API. **A caller can't ask for one.**

- **It is a list of grants**, each saying which bugs, and how much of them. Rules inside a
  grant only ever narrow it.
- **A private grant must name a product, a component or specific bugs.** A keyword alone would
  match bugs everywhere, and ordinary triage could bring one in without anyone meaning to.
- **Private bugs are opt-in.** A bug in a security group is refused unless the grant names that
  group, and so is one whose groups the proxy can't see.

The people who can start an agent with private access would already be able to see those bugs.
The scope is still kept narrow, because everything a run reads can end up with the model, in
its results and in its traces.

## How it answers

- **It refuses, and never adjusts.** If it can't do exactly what was asked, it says what to
  change. It doesn't quietly return less.
- **A refusal reveals nothing.** A bug that doesn't exist and a bug that isn't allowed get the
  same answer. The real reason goes to the log.
- **Searching can leak.** A match in a private comment reveals something even if the comment is
  never shown, so searching the text of comments is a separate permission.
- **It is read-only**, and offers only a few of Bugzilla's endpoints.

## Two keys

The proxy has two Bugzilla keys. For a scope with only public bugs, it uses an account that
can't see anything private, so a mistake in the proxy still exposes nothing. The other key is
used only when the scope names a security group. The proxy won't start if both are the same.

## Why this is not a Google credential

The API signs each token as its own Google service account, so there is no key to create or
rotate. That raises a question: could a run give its token to Google, and act as the API?

It can't, because the token names the proxy as its audience, and Google only accepts tokens
addressed to Google. But that depends on **what the token says**, not on how it is signed. If
the audience were a Google address, the token would give full control of the API's account to
the least trusted part of the system.

So the audience is a constant in the code, not a setting. The address the proxy gets
certificates from is a constant too: whoever controls it could sign tokens for any run.

## Before agents can read private bugs

The proxy limits what a run can read. It doesn't control where that goes next. These have to
be in place first:

- **We know who is asking.** Today a caller of the API says who the person is, and is
  trusted.
- **Runs can be confidential.** Their page, files, traces and notifications have to be
  restricted, and their actions kept from posting in public.
- **Untrusted text is filtered**, because a comment could try to make an agent leak what it
  read.
- **The right people have agreed**: the security team, the Bugzilla team, and those
  responsible for how the model provider handles this data.

## Running an agent locally

An agent whose `compose.yml` includes the proxy's reads Bugzilla through it, with your own
key. By default it sees public bugs only, whatever your key can see.

To let it read a private bug, name the bug's security groups:

```sh
BUG_ID=1899123 BUGZILLA_GROUPS=core-security \
  docker compose --env-file .env -f agents/bug-fix/compose.yml up bug-fix-agent --build
```

**A private bug you open this way still reaches the model provider and the files on your
machine.** The proxy lists every bug it allows or refuses in its log.
