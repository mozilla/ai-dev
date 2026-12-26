# Using Hackbot

This guide is for anyone who works with Hackbot's agents: developers, triagers, sheriffs,
QA, and people who found a Hackbot comment on their bug and want to know what it is. You
don't need to know how it is built.

Read in this order:

1. This page: what Hackbot does and what to expect from it.
2. [Asking Hackbot for help](starting-runs.md): the places you can ask, and how to ask well.
3. [Reviewing what it did](reviewing-results.md): reading a result, approving it, and
   telling us when it is wrong.
4. [The agents](catalog.md): what each one does. Use it as a reference.

## What Hackbot does

You give an agent a piece of work, such as a bug, a revision with review comments or a
feature to test. It investigates on its own, then comes back with a result: a patch, a
comment, an analysis or a report.

Some agents also start by themselves. They watch for new bugs in the components of teams
that opted in, or for failures in CI, and you only see the outcome.

## Try it

The quickest way is to ask about a bug you are working on:

1. Open a **public** bug in Bugzilla.
2. Say what you want in a comment, and request `needinfo?` from `hackbot@mozilla.tld`.
3. Wait for the reply. Hackbot answers on the bug, and clears the needinfo when it does.

Or sign in to the [Hackbot UI](https://hackbot.moz.tools) with your `@mozilla.com` Google
account, choose `bug-fix`, and enter the bug number. You can follow the run from there.

## What to expect

**It takes time.** An agent may download and build Firefox before it can test anything. Some
runs take minutes and some take hours. You don't need to wait: the answer arrives where you
asked, and the Hackbot UI emails you when a run you started there ends.

**It works alone.** An agent can't stop to ask you a question. It works with what is on the
bug or in your request, so a clear request matters. To continue the conversation, ask again
the same way (a new needinfo on a bug, a new mention elsewhere), which starts a new run.

**It can be wrong.** Treat its work like a contribution from someone new to the codebase:
often useful, sometimes confidently mistaken. A confident tone is not evidence. Check the
reasoning, and look at what it says it did and didn't test.

**It doesn't land code.** A patch from Hackbot goes through the same review as any other. A
person decides whether to take it, change it or drop it, and is responsible for what lands.

**It can't see private bugs.** Hackbot works with public information. It ignores a needinfo
on a security-sensitive or otherwise restricted bug, and can't read the bug if you ask from
anywhere else. Don't paste confidential information into a request: results can end up in
public places, and people at Mozilla can read runs in the Hackbot UI.

**It has practical limits.** Agents work on Linux, without your hardware or accounts. They
can't confirm a fix that only shows on Windows, macOS or a particular device, or judge
whether something _looks_ right.

## Who can use it

- **The Hackbot UI** is open to anyone with a `@mozilla.com` account.
- **On Bugzilla and Phabricator**, people with the right permissions can start a run. On
  Bugzilla that means you can edit bugs (`editbugs`). If you can't start one, Hackbot
  stays silent rather than replying.
- **On Slack**, anyone who can mention the app can start a run.

Anyone can read and respond to what Hackbot posts in public.
