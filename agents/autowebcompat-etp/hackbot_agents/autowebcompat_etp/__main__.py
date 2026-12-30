import logging
from datetime import datetime
from typing import Literal

from autowebcompat_tools.inputs import BugDataInput, BugIdInput
from autowebcompat_tools.task import RunTracker, TaskConfig
from hackbot_runtime import (
    BaseAgentInputs,
    HackbotAgentResult,
    HackbotContext,
    run_async,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from .agent import (
    FILTER_LISTS,
    AutowebcompatEtpResult,
    EtpChoice,
    Mode,
    run_autowebcompat_etp,
)

logger = logging.getLogger("autowebcompat-etp")


class AgentInputs(BaseAgentInputs):
    bug_data: str | None = None
    bug_id: int | None = None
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
    # `retest` reruns an old bug with Firefox's ETP exceptions turned off.
    mode: Mode = "investigate"

    model_config = SettingsConfigDict(
        extra="ignore",
        json_schema_extra={
            "anyOf": [{"required": ["bug_data"]}, {"required": ["bug_id"]}]
        },
    )


class LocalSettings(BaseSettings):
    """Options for local runs, which callers can't set."""

    headless: bool = False
    # The target configuration: an ETP category plus any filter lists. "auto"
    # takes the level the bug's summary names, else Strict, and also turns
    # `private` on when the summary names Private Browsing.
    etp: EtpChoice = "auto"
    easylist: bool = False
    easyprivacy: bool = False
    # Test target and baseline in a Private Browsing window.
    private: bool = False
    # Turn that category of the ETP exception list on or off in every mode;
    # unset keeps the ETP level's default (Strict: baseline only; Standard and
    # Off: both). `retest` mode means baseline off.
    exceptions_baseline: bool | None = None
    exceptions_convenience: bool | None = None
    # Load the URL before starting the agent, and stop if Firefox shows an
    # error page for it.
    preflight: bool = True

    model_config = SettingsConfigDict(extra="ignore")


class AutowebcompatResult(HackbotAgentResult):
    result: AutowebcompatEtpResult
    start_time: datetime
    end_time: datetime


async def main(ctx: HackbotContext) -> AutowebcompatResult:
    start_time = datetime.now()
    inputs = AgentInputs()  # type: ignore
    local = LocalSettings()

    if inputs.bug_data is not None:
        input_data: BugDataInput | BugIdInput = BugDataInput(bug_data=inputs.bug_data)
    elif inputs.bug_id is not None:
        input_data = BugIdInput(bug_id=inputs.bug_id)
    else:
        raise ValueError("set either BUG_ID or BUG_DATA")

    tracker = RunTracker()
    result = await run_autowebcompat_etp(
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
        bugzilla_mcp_server={
            "type": "http",
            "url": ctx.broker_endpoint("/mcp"),
        },
        publish_file=ctx.publish_file,
        mode=inputs.mode,
        etp=local.etp,
        filter_lists=tuple(name for name in FILTER_LISTS if getattr(local, name)),
        private=local.private,
        exceptions_baseline=local.exceptions_baseline,
        exceptions_convenience=local.exceptions_convenience,
        run_preflight=local.preflight,
        recorder=ctx.actions,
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
