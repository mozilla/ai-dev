from typing import Annotated

from hackbot_runtime import (
    BaseAgentInputs,
    HackbotContext,
    checkout_revision,
    run_async,
)
from pydantic import Field, model_validator
from pydantic_settings import SettingsConfigDict

from .agent import BugFixResult, run_bug_fix


class AgentInputs(BaseAgentInputs):
    bug_id: int
    # When following up on an existing Phabricator revision (e.g. triggered by a
    # webhook), the revision to update and the comment that mentioned Hackbot.
    # Both are omitted for a plain "fix this bug" run and for Bugzilla needinfo.
    revision_id: int | None = None
    comment: Annotated[str | None, Field(min_length=1)] = None
    # Set only by a Bugzilla flag.needinfo webhook. Its presence selects the
    # follow-up mode and lets the API clear that exact flag after the response.
    bugzilla_needinfo_flag_id: Annotated[int | None, Field(gt=0)] = None
    # Set only by a Slack mention: the thread it was written in. The comment
    # is then the mention and the messages of that thread.
    slack_channel: str | None = None
    slack_thread_ts: str | None = None
    model: str | None = None
    max_turns: int | None = None
    effort: str | None = None

    # Which of these go together, for hackbot-api to check before it starts a run.
    model_config = SettingsConfigDict(
        extra="ignore",
        json_schema_extra={
            "not": {"required": ["bugzilla_needinfo_flag_id", "revision_id"]},
            "dependentRequired": {
                "bugzilla_needinfo_flag_id": ["comment"],
                "revision_id": ["comment"],
                "slack_thread_ts": ["comment"],
            },
            "dependentSchemas": {
                "comment": {
                    "anyOf": [
                        {"required": ["revision_id"]},
                        {"required": ["bugzilla_needinfo_flag_id"]},
                        {"required": ["slack_thread_ts"]},
                    ]
                }
            },
        },
    )

    @model_validator(mode="after")
    def _validate_mode(self) -> AgentInputs:
        """Require exactly one coherent normal, Phabricator, Bugzilla, or Slack mode."""
        if self.bugzilla_needinfo_flag_id is not None:
            if self.revision_id is not None:
                raise ValueError(
                    "bugzilla_needinfo_flag_id cannot be combined with revision_id"
                )
            if not self.comment:
                raise ValueError(
                    "comment (COMMENT) is required when "
                    "bugzilla_needinfo_flag_id is set"
                )
        elif self.revision_id is not None and not self.comment:
            raise ValueError(
                "comment (COMMENT) is required when revision_id is set, to "
                "respond on the revision"
            )
        return self


async def main(ctx: HackbotContext) -> BugFixResult:
    inputs = AgentInputs()
    bugzilla_mcp_server = {"type": "http", "url": ctx.broker_endpoint("/bugzilla/mcp")}
    phabricator_mcp_server = {
        "type": "http",
        "url": ctx.broker_endpoint("/phabricator/mcp"),
    }

    if inputs.revision_id:
        await checkout_revision(ctx, inputs.revision_id, ctx.broker_url)
    else:
        await ctx.prepare_repo()

    return await run_bug_fix(
        bugzilla_mcp_server=bugzilla_mcp_server,
        phabricator_mcp_server=phabricator_mcp_server,
        source_repo=ctx.repo_path,
        fx_ctx=ctx.firefox,
        bug=inputs.bug_id,
        revision_id=inputs.revision_id,
        comment=inputs.comment,
        bugzilla_needinfo_flag_id=inputs.bugzilla_needinfo_flag_id,
        slack_channel=inputs.slack_channel,
        slack_thread_ts=inputs.slack_thread_ts,
        model=inputs.model,
        max_turns=inputs.max_turns,
        effort=inputs.effort,
        log=ctx.log_path,
        verbose=True,
        actions_recorder=ctx.actions,
    )


if __name__ == "__main__":
    run_async(main)
