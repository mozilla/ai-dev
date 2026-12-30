# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""Dataset eval: run an agent over a dataset, grade every example, log to Weave."""

from typing import Annotated, Literal

from hackbot_runtime import (
    AgentError,
    BaseAgentInputs,
    HackbotAgentResult,
    HackbotContext,
    run_async,
)
from pydantic import Field
from pydantic_settings import SettingsConfigDict

from . import dataset
from .runner import Experiment, Runner


class AgentInputs(BaseAgentInputs):
    # Weave dataset ref, pinned by version (`name:digest`).
    dataset: str
    agent: Literal["prompt-executor"] = "prompt-executor"
    harness: Literal[
        "claude_code", "codex", "oh_my_pi", "opencode", "deepseek_harness"
    ] = "claude_code"
    model: str = "claude-sonnet-5-5"
    effort: str = "high"
    reps: Annotated[int, Field(ge=1)] = 1
    # Row ids to run; all when empty.
    tasks: list[str] = []
    example_timeout_min: Annotated[int, Field(ge=1)] = 120
    judge_model: str = "claude-sonnet-5-5"
    judge_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    # Weave prompt ref with the judge's rubric.
    judge_rubric: str
    # Appended to the experiment's name, for what its configuration doesn't show.
    label: Annotated[str | None, Field(max_length=64)] = None
    # Where the evaluation and traces are logged. The runtime reads it.
    weave_project: str | None = None

    model_config = SettingsConfigDict(extra="ignore", env_ignore_empty=True)


class DatasetEvalResult(HackbotAgentResult):
    experiment: str
    firefox_commit: str
    summary: dict
    weave_url: str | None = None


async def main(ctx: HackbotContext) -> DatasetEvalResult:
    inputs = AgentInputs()
    rows = dataset.load(inputs.dataset)
    if inputs.tasks:
        rows = [row for row in rows if row["id"] in inputs.tasks]
    if not rows:
        raise AgentError(f"no examples to run in {inputs.dataset}")
    shared = BaseAgentInputs.model_fields
    exp = Experiment(**inputs.model_dump(exclude={"tasks", "weave_project", *shared}))
    return DatasetEvalResult(num_turns=0, **await Runner(exp, ctx, rows).run())


if __name__ == "__main__":
    run_async(main)
