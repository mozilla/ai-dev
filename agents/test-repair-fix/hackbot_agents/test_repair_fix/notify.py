# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""The email that hands a proposed patch to the culprit's author.

Recorded as an action, like the test-repair notifications, and copied to the team
apply-side. It is written for the developer: what is wrong with their patch, the
fix, and how to use it. The analysis recommends an action, not its outcome.
"""

from hackbot_agents.test_repair.notify import (
    BUG_URL,
    GIT_COMMIT_URL,
    RUN_URL,
    failing_bullet,
    groups_label,
    jobs_bullet,
    md_link,
    push_bullet,
)
from hackbot_agents.test_repair.resolve import Investigation
from hackbot_runtime.actions.email import PATCH_PLACEHOLDER, demote_headings

from .agent import TestRepairFixResult


def recipients(
    result: TestRepairFixResult,
    culprit_author: str | None,
    classification: str | None = None,
) -> list[str]:
    """The culprit's author, when there is a patch for them to review."""
    # Treeherder can misclassify a regression as intermittent, so the patch may
    # still help, but a regression email for an intermittent confuses the author.
    if classification and "intermittent" in classification:
        return []
    if result.proposed_patch and culprit_author:
        return [culprit_author]
    return []


def _commit_md(sha: str) -> str:
    return md_link(GIT_COMMIT_URL.format(sha=sha), f"`{sha[:12]}`")


def _why_paragraph(
    result: TestRepairFixResult, culprit_author: str | None, addressed: bool
) -> list[str]:
    """Tell the author up front why they are on the email."""
    if not addressed:
        return []
    return [
        f"**{culprit_author}**, the tests below regressed with your"
        f" {_commit_md(result.culprit_commit)}. If the change is still in the tree,"
        " land the fix as a follow-up. If it was backed out, fold the fix into"
        " your change before relanding.",
        "",
    ]


def _culprit_bullet(result: TestRepairFixResult, culprit_author: str | None) -> str:
    by = f" by {culprit_author}" if culprit_author else ""
    line = f"- **Culprit:** {_commit_md(result.culprit_commit)}{by}"
    if result.culprit_bug:
        line += ", " + md_link(
            BUG_URL.format(bug_id=result.culprit_bug), f"bug {result.culprit_bug}"
        )
    return line


def _revision_note(
    bug_id: int | None, run_url: str, parent_revision: int | None
) -> str:
    """A pending revision tells us how the patch is filed, not whether it landed."""
    target = ""
    if parent_revision is not None:
        target = f" stacked on D{parent_revision}"
    elif bug_id is not None:
        target = " on " + md_link(BUG_URL.format(bug_id=bug_id), f"bug {bug_id}")
    return (
        f"**Phabricator:** *Apply pending actions* on the {md_link(run_url, 'run page')}"
        f" files this patch as a WIP revision{target}."
    )


def _fix_section(result: TestRepairFixResult) -> list[str]:
    """The fix when there is one, else the summary: they say the same thing."""
    if result.fix.strip():
        return ["", "## Fix", "", demote_headings(result.fix)]
    if result.summary.strip():
        return ["", result.summary.strip()]
    return []


def build_email(
    result: TestRepairFixResult,
    investigation: Investigation,
    *,
    task_id: str,
    run_id: str,
    analysis_run_id: str,
    culprit_author: str | None = None,
    classification: str | None = None,
    revision_pending: bool = False,
    parent_revision: int | None = None,
) -> tuple[str, str]:
    """The subject and markdown body of the patch email.

    ``revision_pending`` means the run recorded a ``phabricator.submit_patch``
    action that is waiting for approval, so the email says how to apply it;
    ``parent_revision`` is the culprit's revision it stacks on, when known.
    """
    verified = "verified" if result.verified else "unverified"
    subject = (
        f"[test-repair-fix] Patch for {groups_label(investigation)} regressed by"
        f" {result.culprit_commit[:12]}, {verified} ({investigation.project})"
    )
    run_url = RUN_URL.format(run_id=run_id)
    addressed = bool(recipients(result, culprit_author, classification))
    lines = [
        "# Proposed fix",
        "",
        *_why_paragraph(result, culprit_author, addressed),
        failing_bullet(investigation),
        jobs_bullet(investigation, task_id),
        push_bullet(investigation),
        _culprit_bullet(result, culprit_author),
        f"- **Analysis:** {RUN_URL.format(run_id=analysis_run_id)}",
        f"- **Hackbot Run:** {run_url}",
    ]
    lines += _fix_section(result)
    if revision_pending:
        lines += ["", _revision_note(result.culprit_bug, run_url, parent_revision)]
    if result.proposed_patch:
        # The diff itself is substituted for the placeholder when the mail is sent,
        # from the same artifact it attaches.
        lines += ["", "## Proposed patch", "", "```diff", PATCH_PLACEHOLDER, "```"]
    return subject, "\n".join(lines)
