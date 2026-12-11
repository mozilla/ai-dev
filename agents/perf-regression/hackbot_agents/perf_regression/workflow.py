# Copyright 2026 Mozilla Foundation
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""Single-candidate Try submission and investigation reporting."""

from collections.abc import Awaitable, Callable


def format_report(proposal: dict | None, state: dict) -> str:
    """Render analysis and Try submission details for Hackbot's Markdown view."""
    sections = [f"**Outcome:** {state.get('summary', state['status'])}"]
    if proposal:
        for heading, field in (
            (
                "Candidate change" if proposal["has_candidate"] else "Investigation",
                "summary",
            ),
            ("Where the regression occurs", "regression_location"),
            ("Why the regression happened", "root_cause"),
            ("Evidence and limitations", "profile_evidence"),
        ):
            sections.append(
                f"## {heading}\n\n{proposal.get(field) or 'Not established.'}"
            )
        checks = proposal.get("correctness_checks", [])
        sections.append(
            "## Correctness checks\n\n"
            + ("\n".join(f"- {check}" for check in checks) or "No checks reported.")
        )
        if state["status"] != "running":
            sections.append(
                "## Suggested next steps\n\n"
                + (proposal.get("next_steps") or "None suggested.")
            )
    if state["status"] == "try_push_recorded":
        sections.append(
            "## Try submission\n\n"
            "See the run's actions for its submission status and Try link."
        )
    elif state["status"] == "try_push_submitted":
        url = state["try_push"]["url"]
        sections.append(f"## Try submission\n\n[View results in Treeherder]({url})")
    return "\n\n".join(sections) + "\n"


async def run_attempts(
    *,
    max_attempts: int,
    propose: Callable[[int, list[dict]], Awaitable[dict]],
    publish_baselines: Callable[[], Awaitable[None]],
    submit: Callable[[int], Awaitable[dict]],
    checkpoint: Callable[[dict], None],
) -> dict:
    if max_attempts != 1:
        raise ValueError("max_attempts must be 1")
    attempts = []
    proposal = await propose(1, attempts)
    if not proposal["has_candidate"]:
        result = {
            "status": "no_solution",
            "summary": proposal["summary"],
            "attempts": attempts,
        }
        checkpoint(result)
        return result
    attempt = {"number": 1, "proposal": proposal, "status": "running"}
    attempts.append(attempt)
    checkpoint({"status": "running", "attempts": attempts})
    await publish_baselines()
    submission = await submit(1)
    if submission.get("pending"):
        status = "try_push_recorded"
        summary = "Recorded a Try push for the candidate."
    else:
        status = "try_push_submitted"
        summary = "Submitted the candidate to Try."
    attempt.update(status=status, ci=submission)
    result = {
        "status": status,
        "summary": summary,
        "attempts": attempts,
        "try_push": submission,
    }
    checkpoint(result)
    return result
