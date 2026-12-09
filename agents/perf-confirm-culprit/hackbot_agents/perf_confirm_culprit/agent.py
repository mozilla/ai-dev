"""Identify which commit in a push (or push range) caused a performance regression.

Single-revision mode: receives one HG revision; fetches all changesets in that push.
Range mode: receives revision (tip) + base_revision; fetches every push between
  base_revision (exclusive) and revision (inclusive) via the HG pushlog fromchange/tochange
  parameters.

In both modes the agent reads each linked Bugzilla bug (skipping confidential ones),
inspects the diff, and reasons about which revision most plausibly caused the performance
change. When the primary culprit signal is weak it also lists up to 3 alternate candidates.
No Bugzilla writes are made.
"""

import json
import re
import sys
from pathlib import Path
from typing import Literal

from agent_tools import mozilla_vcs
from agent_tools.claude_sdk import build_sdk_server
from agent_tools.mozilla_vcs import MozillaVcsContext
from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKClient,
    McpServerConfig,
    ResultMessage,
)
from hackbot_runtime import AgentError, HackbotAgentResult
from hackbot_runtime.claude import Reporter
from pydantic import BaseModel

from .config import BUGZILLA_READ_TOOLS, MOZILLA_VCS_TOOLS

HERE = Path(__file__).resolve().parent

_JSON_BLOCK = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)

Verdict = Literal["match", "mismatch", "inconclusive", "skipped_confidential"]


class RevisionVerdict(BaseModel):
    changeset: str
    bug_id: int | None
    verdict: Verdict
    reasoning: str
    files_changed: list[str]


class CulpritCandidate(BaseModel):
    """A plausible alternate culprit when the primary match is weak or absent."""

    changeset: str
    bug_id: int | None
    reasoning: str


class PerfConfirmCulpritResult(HackbotAgentResult):
    push_revision: str
    base_revision: str | None = None  # set only for range runs
    changesets_found: int
    verdicts: list[RevisionVerdict]
    culprit_changeset: str | None
    culprit_bug_id: int | None
    overall_conclusion: str
    alternate_culprits: list[CulpritCandidate] = []  # up to 3, decreasing confidence
    failure_reason: str | None = None
    auto_apply: bool = False


def _parse_result(
    text: str | None, push_revision: str, base_revision: str | None
) -> dict:
    if not text:
        return {}
    matches = _JSON_BLOCK.findall(text)
    if not matches:
        return {}
    try:
        data = json.loads(matches[-1])
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}

    raw_verdicts = data.get("verdicts") or []
    verdicts = []
    for v in raw_verdicts:
        if not isinstance(v, dict):
            continue
        try:
            verdicts.append(
                RevisionVerdict(
                    changeset=str(v.get("changeset", "")),
                    bug_id=int(v["bug_id"])
                    if isinstance(v.get("bug_id"), int)
                    else None,
                    verdict=v.get("verdict", "inconclusive"),
                    reasoning=str(v.get("reasoning", "")),
                    files_changed=v.get("files_changed") or [],
                )
            )
        except Exception as exc:
            print(
                f"[perf_confirm_culprit] skipping malformed verdict {v}: {exc}",
                file=sys.stderr,
            )
            continue

    raw_alternates = data.get("alternate_culprits") or []
    alternate_culprits = []
    for a in raw_alternates[:3]:  # enforce max-3 at parse time
        if not isinstance(a, dict):
            continue
        try:
            alternate_culprits.append(
                CulpritCandidate(
                    changeset=str(a.get("changeset", "")),
                    bug_id=int(a["bug_id"])
                    if isinstance(a.get("bug_id"), int)
                    else None,
                    reasoning=str(a.get("reasoning", "")),
                )
            )
        except Exception as exc:
            print(
                f"[perf_confirm_culprit] skipping malformed alternate culprit {a}: {exc}",
                file=sys.stderr,
            )
            continue

    culprit_changeset = data.get("culprit_changeset")
    culprit_bug_id = data.get("culprit_bug_id")

    return {
        "push_revision": push_revision,
        "base_revision": base_revision,
        "changesets_found": len(verdicts),
        "verdicts": verdicts,
        "culprit_changeset": culprit_changeset
        if isinstance(culprit_changeset, str)
        else None,
        "culprit_bug_id": int(culprit_bug_id)
        if isinstance(culprit_bug_id, int)
        else None,
        "overall_conclusion": str(data.get("overall_conclusion", "")),
        "alternate_culprits": alternate_culprits,
        "failure_reason": (
            data.get("failure_reason")
            if isinstance(data.get("failure_reason"), str)
            else None
        ),
    }


def _build_user_prompt(
    revision: str,
    repo: str,
    performance_summary_markdown: str,
    base_revision: str | None,
) -> str:
    if base_revision:
        pushlog_url = (
            f"https://hg.mozilla.org/{repo}/json-pushes?"
            f"fromchange={base_revision}&tochange={revision}&version=2&full=1"
        )
        intro = (
            f"Analyze this push range to identify which commit most plausibly "
            f"caused the performance change.\n\n"
            f"Tip revision: {revision}\n"
            f"Base revision (exclusive): {base_revision}\n"
            f"Repository: {repo}\n\n"
            f"The pushlog URL below returns every push between the base (exclusive) "
            f"and the tip (inclusive). Iterate over ALL pushes and ALL changesets "
            f"within them — do not stop after the first push."
        )
    else:
        pushlog_url = (
            f"https://hg.mozilla.org/{repo}/json-pushes?"
            f"changeset={revision}&version=2&full=1"
        )
        intro = (
            f"Analyze this push to identify which commit most plausibly caused "
            f"the performance change.\n\n"
            f"Push revision: {revision}\n"
            f"Repository: {repo}"
        )

    return (
        f"{intro}\n\n"
        f"Performance change summary:\n{performance_summary_markdown}\n\n"
        f"Start by fetching all changesets from:\n"
        f"  {pushlog_url}\n\n"
        f"Then for each changeset: read the commit info, the linked Bugzilla bug "
        f"(if accessible), and the diff. Submit your structured verdict in a "
        f"final ```json block when done."
    )


async def run_perf_confirm_culprit(
    *,
    bugzilla_mcp_server: McpServerConfig,
    revision: str,
    repo: str,
    performance_summary_markdown: str,
    base_revision: str | None = None,
    model: str | None = None,
    max_turns: int | None = None,
    effort: str | None = None,
    verbose: bool = False,
    log: Path | None = None,
) -> PerfConfirmCulpritResult:
    system_prompt = (HERE / "prompts" / "system.md").read_text()
    vcs_server = build_sdk_server("mozilla_vcs", MozillaVcsContext(), mozilla_vcs.TOOLS)
    user_prompt = _build_user_prompt(
        revision, repo, performance_summary_markdown, base_revision
    )

    options = ClaudeAgentOptions(
        system_prompt=system_prompt,
        mcp_servers={
            "bugzilla": bugzilla_mcp_server,
            "mozilla_vcs": vcs_server,
        },
        allowed_tools=[
            "WebFetch",
            *BUGZILLA_READ_TOOLS,
            *MOZILLA_VCS_TOOLS,
        ],
        model=model,
        max_turns=max_turns,
        **({"effort": effort} if effort else {}),
        setting_sources=[],
    )

    label = revision[:12] + (f"..{base_revision[:12]}" if base_revision else "")
    result_msg: ResultMessage | None = None
    with Reporter(verbose=verbose, log_path=log) as reporter:
        reporter.header(label)
        async with ClaudeSDKClient(options=options) as client:
            await client.query(user_prompt)
            async for msg in client.receive_response():
                reporter.message(msg)
                if isinstance(msg, ResultMessage):
                    result_msg = msg

    if result_msg is None:
        raise AgentError(f"{label}: agent produced no result message")
    if result_msg.is_error:
        raise AgentError(
            f"{label}: agent failed: {result_msg.result or result_msg.subtype}"
        )

    parsed = _parse_result(result_msg.result, revision, base_revision)
    if not parsed:
        print(
            "[perf_confirm_culprit] could not parse structured result from final message",
            file=sys.stderr,
        )
        return PerfConfirmCulpritResult(
            push_revision=revision,
            base_revision=base_revision,
            changesets_found=0,
            verdicts=[],
            culprit_changeset=None,
            culprit_bug_id=None,
            overall_conclusion=result_msg.result or "",
            alternate_culprits=[],
            failure_reason="could not parse structured result",
            num_turns=result_msg.num_turns,
            total_cost_usd=result_msg.total_cost_usd,
        )

    return PerfConfirmCulpritResult(
        num_turns=result_msg.num_turns,
        total_cost_usd=result_msg.total_cost_usd,
        **parsed,
    )
