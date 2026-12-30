import logging
from datetime import datetime
from typing import Annotated, Literal

from autowebcompat_tools.inputs import BugDataInput, BugIdInput
from autowebcompat_tools.task import RunTracker, TaskConfig
from hackbot_runtime import (
    BaseAgentInputs,
    HackbotAgentResult,
    HackbotContext,
    checkout_revision,
    run_async,
)
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .agent import AutowebcompatInterventionResult, run_autowebcompat_intervention
from .config import CHECKOUT_DEPTH, PHABRICATOR_READ_TOOLS

logger = logging.getLogger("autowebcompat-intervention")


class AgentInputs(BaseAgentInputs):
    bug_data: str | None = None
    bug_id: int | None = None
    revision_id: int | None = None
    comment: Annotated[str | None, Field(min_length=1)] = None
    model: str | None = None
    max_turns: int | None = None
    effort: (
        Literal["low"]
        | Literal["medium"]
        | Literal["high"]
        | Literal["xhigh"]
        | Literal["max"]
        | None
    ) = None

    # The validators below, for hackbot-api to check before it starts a run.
    model_config = SettingsConfigDict(
        extra="ignore",
        json_schema_extra={
            "anyOf": [{"required": ["bug_data"]}, {"required": ["bug_id"]}],
            "dependentRequired": {
                "revision_id": ["comment", "bug_id"],
                "comment": ["revision_id"],
            },
        },
    )

    @model_validator(mode="after")
    def require_subject(self) -> AgentInputs:
        if self.bug_data is None and self.bug_id is None:
            raise ValueError("provide at least one of bug_data (BUG_DATA) or bug_id")
        return self

    @model_validator(mode="after")
    def require_follow_up_context(self) -> "AgentInputs":
        if self.revision_id is not None:
            if not self.comment:
                raise ValueError(
                    "comment (COMMENT) is required when revision_id is set, to "
                    "respond on the revision"
                )
            if self.bug_id is None:
                raise ValueError("bug_id (BUG_ID) is required when revision_id is set")
        elif self.comment is not None:
            raise ValueError("comment (COMMENT) requires revision_id")
        return self


class LocalSettings(BaseSettings):
    """Options for local runs, which callers can't set."""

    headless: bool = False

    model_config = SettingsConfigDict(extra="ignore")


class AutowebcompatResult(HackbotAgentResult):
    result: AutowebcompatInterventionResult
    start_time: datetime
    end_time: datetime


async def main(ctx: HackbotContext) -> AutowebcompatResult:
    start_time = datetime.now()
    inputs = AgentInputs()  # type: ignore
    local = LocalSettings()
    bugzilla_mcp_server = {"type": "http", "url": ctx.broker_endpoint("/bugzilla/mcp")}
    phabricator_mcp_server = {
        "type": "http",
        "url": ctx.broker_endpoint("/phabricator/mcp"),
    }

    if inputs.revision_id is not None:
        await checkout_revision(
            ctx, inputs.revision_id, ctx.broker_url, depth=CHECKOUT_DEPTH
        )
    else:
        await ctx.prepare_repo(depth=CHECKOUT_DEPTH)

    if inputs.bug_data is not None:
        input_data: BugDataInput | BugIdInput = BugDataInput(bug_data=inputs.bug_data)
    else:
        assert inputs.bug_id is not None
        input_data = BugIdInput(bug_id=inputs.bug_id)

    tracker = RunTracker()
    result = await run_autowebcompat_intervention(
        TaskConfig(
            model=inputs.model,
            max_turns=inputs.max_turns,
            effort=inputs.effort,
            log=ctx.log_path,
            verbose=True,
            headless=local.headless,
        ),
        tracker,
        input_data,
        source_repo=ctx.repo_path,
        fx_ctx=ctx.firefox,
        bugzilla_mcp_server=bugzilla_mcp_server,
        phabricator_mcp_server=phabricator_mcp_server,
        phabricator_read_tools=PHABRICATOR_READ_TOOLS,
        actions_recorder=ctx.actions,
        revision_id=inputs.revision_id,
        comment=inputs.comment,
    )
    end_time = datetime.now()

    result = AutowebcompatResult(
        result=result,
        num_turns=tracker.num_turns,
        total_cost_usd=tracker.total_cost_usd,
        start_time=start_time,
        end_time=end_time,
    )
    logger.info("Run completed with result: %s", result)
    return result


if __name__ == "__main__":
    run_async(main)
