import logging
from typing import Annotated

from hackbot_runtime import BaseAgentInputs, HackbotContext, run_async
from pydantic import Field
from pydantic_settings import SettingsConfigDict

from .agent import UpliftResult, run_uplift
from .models import EFFORT, FULL_SHA_PATTERN, MODEL, UpliftSource

logger = logging.getLogger(__name__)


class AgentInputs(BaseAgentInputs):
    """The per-run inputs, read from the environment the platform sets.

    hackbot-api upper-cases each field name and JSON-encodes lists.
    """

    # The stable branch ref to uplift onto, e.g. `release`, `beta`, `esr128`.
    target_branch: str

    # The exact commit to uplift onto. A branch name moves, so a caller
    # reproducing a specific uplift should pin it; otherwise the tip is used.
    target_commit: Annotated[str | None, Field(pattern=FULL_SHA_PATTERN)] = None

    # The patches to apply onto the branch, in this order; a stack is several.
    sources: Annotated[list[UpliftSource], Field(min_length=1)]

    # The originating bug, for context when a conflict's intent is unclear.
    bug_id: int | None = None

    # Named here rather than left to the SDK or the API: either default can
    # move, and a run resolves conflicts differently when it does, so the pin
    # is what makes a redeploy something we choose and retest.
    model: str = MODEL
    effort: str = EFFORT

    # No pin: the run is bounded by what it has to apply, not by a turn count.
    max_turns: int | None = None

    # Compose passes unset inputs as empty strings (``${BUG_ID:-}``).
    model_config = SettingsConfigDict(extra="ignore", env_ignore_empty=True)


async def main(ctx: HackbotContext) -> UpliftResult:
    inputs = AgentInputs()

    # Pin the checkout before anything else reads the tree.
    ref = inputs.target_commit or inputs.target_branch
    logger.debug("Preparing the source checkout at %s.", ref)
    source_repo = await ctx.prepare_repo(ref=ref)

    return await run_uplift(
        bugzilla_mcp_server={
            "type": "http",
            "url": ctx.broker_endpoint("/bugzilla/mcp"),
        },
        phabricator_mcp_server={
            "type": "http",
            "url": ctx.broker_endpoint("/phabricator/mcp"),
        },
        # For the Conduit proxy, which diffs are fetched through.
        broker_url=ctx.broker_url,
        source_repo=source_repo,
        target_branch=inputs.target_branch,
        target_commit=inputs.target_commit,
        sources=inputs.sources,
        bug_id=inputs.bug_id,
        model=inputs.model,
        max_turns=inputs.max_turns,
        effort=inputs.effort,
        log=ctx.log_path,
        verbose=True,
        publish_file=ctx.publish_file,
    )


if __name__ == "__main__":
    run_async(main)
