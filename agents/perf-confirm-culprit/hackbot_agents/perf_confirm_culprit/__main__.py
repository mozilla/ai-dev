import logging

from hackbot_runtime import HackbotContext, run_async
from pydantic_settings import BaseSettings, SettingsConfigDict

from .agent import PerfConfirmCulpritResult, run_perf_confirm_culprit

logger = logging.getLogger("perf-confirm-culprit")


class AgentInputs(BaseSettings):
    # Every field here MUST also appear in compose.yml's environment list, or
    # Docker drops it and the default silently applies.
    broker_url: str
    revision: str
    performance_summary_markdown: str
    repo: str = "autoland"
    # Optional: when set, enables push-range mode (fromchange=base_revision,
    # tochange=revision). The base_revision push itself is NOT analysed (exclusive).
    base_revision: str | None = None
    model: str | None = None
    max_turns: int | None = None
    effort: str | None = None

    model_config = SettingsConfigDict(extra="ignore")

    @property
    def bugzilla_mcp_url(self) -> str:
        return f"{self.broker_url.rstrip('/')}/mcp"


async def main(ctx: HackbotContext) -> PerfConfirmCulpritResult:
    inputs = AgentInputs()  # type: ignore[call-arg]
    bugzilla_mcp_server = {"type": "http", "url": inputs.bugzilla_mcp_url}

    result = await run_perf_confirm_culprit(
        bugzilla_mcp_server=bugzilla_mcp_server,
        revision=inputs.revision,
        repo=inputs.repo,
        performance_summary_markdown=inputs.performance_summary_markdown,
        base_revision=inputs.base_revision,
        model=inputs.model,
        max_turns=inputs.max_turns,
        effort=inputs.effort,
        log=ctx.log_path,
        verbose=True,
    )
    logger.info(
        "perf-confirm-culprit %s: culprit=%s conclusion=%s",
        inputs.revision[:12],
        result.culprit_changeset,
        result.overall_conclusion[:120] if result.overall_conclusion else None,
    )
    return result


if __name__ == "__main__":
    run_async(main)
