from hackbot_runtime import AgentError, HackbotContext, run_async
from pydantic_settings import BaseSettings, SettingsConfigDict

from .agent import TestPlanGeneratorResult, run_test_plan_generator
from .firefox_install import Channel, install_firefox

# The feature description, test scope and any other notes, written by the caller.
DETAILS_NAME = "details.md"


class AgentInputs(BaseSettings):
    feature_name: str
    channel: Channel = "nightly"
    model: str | None = None
    max_turns: int | None = None
    effort: str | None = None

    model_config = SettingsConfigDict(extra="ignore")


async def main(ctx: HackbotContext) -> TestPlanGeneratorResult:
    inputs = AgentInputs()

    files = {path.name: path for path in ctx.download_input_attachments()}
    details = files.pop(DETAILS_NAME, None)
    if details is None:
        raise AgentError(f"the run has no {DETAILS_NAME} attachment")

    firefox = install_firefox(inputs.channel)

    result = await run_test_plan_generator(
        feature_name=inputs.feature_name,
        details=details.read_text(),
        attachments=list(files.values()),
        model=inputs.model,
        max_turns=inputs.max_turns,
        effort=inputs.effort,
        firefox_path=str(firefox.binary),
        build=firefox.build,
        log=ctx.log_path,
        verbose=True,
        actions_recorder=ctx.actions,
    )
    return result


if __name__ == "__main__":
    run_async(main)
