"""Slack messages for the runs that need a person: held and failed.

A confident run lands on the bug and says nothing here; the bug is the record. A
held run's writes wait in the hackbot UI, and a failed run writes nothing, so in
both cases this channel is the only signal. hackbot-api applies
``slack.post_message`` even for a held run (``always_apply_actions``).

A run that crashes outright, or times out, never reaches this code, and
hackbot-api applies nothing from a failed run, so those go unreported here.
"""

from hackbot_runtime.actions.recorder import ActionsRecorder
from hackbot_runtime.actions.slack import HACKBOT_UI_URL, record_message

CHANNEL = "#perf-triage"
BUG_URL = "https://bugzilla.mozilla.org/show_bug.cgi?id={bug_id}"
RUN_URL = HACKBOT_UI_URL.rstrip("/") + "/runs/{run_id}"

_BUGZILLA = ("bugzilla.add_comment", "bugzilla.update_bug")


def _headline(bug_id: int, summary: str | None) -> str:
    line = f"*<{BUG_URL.format(bug_id=bug_id)}|Bug {bug_id}>*"
    return f"{line} {summary.strip()}" if summary and summary.strip() else line


def held_message(
    bug_id: int,
    summary: str | None,
    *,
    run_id: str,
    impact: str,
    flipping: list[str],
) -> str:
    why = f" Unsettled inputs: {', '.join(flipping)}." if flipping else ""
    return "\n".join(
        [
            _headline(bug_id, summary),
            f":hourglass: *Held for review.* Rated {impact}, not posted.{why}",
            f"<{RUN_URL.format(run_id=run_id)}|Review and apply in hackbot>",
        ]
    )


def failed_message(
    bug_id: int, summary: str | None, *, run_id: str, reason: str
) -> str:
    return "\n".join(
        [
            _headline(bug_id, summary),
            f":x: *Triage failed:* {reason}",
            f"<{RUN_URL.format(run_id=run_id)}|Run details>",
        ]
    )


def record_held(
    recorder: ActionsRecorder,
    bug_id: int,
    summary: str | None,
    *,
    run_id: str,
    impact: str,
    flipping: list[str],
) -> dict | None:
    """Report a held run, if it recorded anything for the bug to wait on."""
    if not any(a["type"] in _BUGZILLA for a in recorder.actions):
        return None
    return record_message(
        recorder,
        CHANNEL,
        held_message(bug_id, summary, run_id=run_id, impact=impact, flipping=flipping),
    )


def record_failed(
    recorder: ActionsRecorder,
    bug_id: int,
    summary: str | None,
    *,
    run_id: str,
    reason: str,
) -> dict:
    return record_message(
        recorder,
        CHANNEL,
        failed_message(bug_id, summary, run_id=run_id, reason=reason),
    )
