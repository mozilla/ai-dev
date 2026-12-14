# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""A gate that drops review comments that repeat what a revision already says."""

from logging import getLogger
from typing import Annotated

from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain.chat_models import BaseChatModel, init_chat_model
from langchain.messages import HumanMessage
from pydantic import BaseModel, Field

from bugbug.tools.base import GenerativeModelTool
from bugbug.tools.code_review.data_types import DedupDecision, GeneratedReviewComment
from bugbug.tools.code_review.review_state import ReviewState, ReviewThread
from bugbug.tools.comment_dedup.prompts import (
    CANDIDATE_TEMPLATE,
    DEDUP_PROMPT_TEMPLATE,
    REPLY_TEMPLATE,
    THREAD_TEMPLATE,
)
from bugbug.tools.core.llms import DEFAULT_ANTHROPIC_MODEL

logger = getLogger(__name__)


class DedupResponse(BaseModel):
    """The response from the de-duplication gate."""

    decisions: Annotated[
        list[DedupDecision],
        Field(
            description=(
                "One decision for each candidate that duplicates a thread. "
                "Candidates that are new are left out."
            )
        ),
    ]


class CommentDedupTool(GenerativeModelTool):
    """Find candidate review comments that repeat an existing review thread."""

    def __init__(
        self, llm: BaseChatModel, target_software: str = "Mozilla Firefox"
    ) -> None:
        self.target_software = target_software
        self.agent = create_agent(llm, response_format=ProviderStrategy(DedupResponse))

    @classmethod
    def create(cls, **kwargs):
        """Instantiate the tool, creating a default model if none is given."""
        if "llm" not in kwargs:
            kwargs["llm"] = init_chat_model(DEFAULT_ANTHROPIC_MODEL, effort="high")

        return cls(**kwargs)

    async def run(
        self,
        candidates: list[GeneratedReviewComment],
        review_state: ReviewState,
    ) -> dict[int, DedupDecision]:
        """Return a decision for each duplicate candidate, keyed by candidate index.

        No model call is made when there are no candidates or no threads.
        """
        if not candidates or not review_state.threads:
            return {}

        prompt = DEDUP_PROMPT_TEMPLATE.format(
            target_software=self.target_software,
            threads="\n".join(format_thread(thread) for thread in review_state.threads),
            candidates="\n".join(
                format_candidate(index, candidate)
                for index, candidate in enumerate(candidates)
            ),
        )

        logger.debug(
            "Checking %s candidates against %s threads.",
            len(candidates),
            len(review_state.threads),
        )
        result = await self.agent.ainvoke({"messages": [HumanMessage(prompt)]})

        return validate_decisions(
            result["structured_response"].decisions,
            num_candidates=len(candidates),
            thread_ids={thread.comment_id for thread in review_state.threads},
        )


def format_thread(thread: ReviewThread) -> str:
    return THREAD_TEMPLATE.format(
        thread_id=thread.comment_id,
        filename=thread.filename,
        start_line=thread.start_line,
        end_line=thread.end_line,
        author_kind=thread.author_kind,
        status="done" if thread.is_done else "open",
        anchor_text=thread.anchor_text or "(unavailable)",
        content=thread.content,
        replies="".join(
            REPLY_TEMPLATE.format(author_kind=reply.author_kind, content=reply.content)
            for reply in thread.replies
        ),
    )


def format_candidate(index: int, candidate: GeneratedReviewComment) -> str:
    return CANDIDATE_TEMPLATE.format(
        index=index,
        filename=candidate.file,
        line=candidate.code_line,
        content=candidate.comment,
    )


def validate_decisions(
    decisions: list[DedupDecision], num_candidates: int, thread_ids: set[int]
) -> dict[int, DedupDecision]:
    """Keep the first valid decision per candidate.

    A decision naming an unknown candidate or thread is ignored, so the
    candidate is posted rather than dropped by mistake.
    """
    valid_decisions: dict[int, DedupDecision] = {}
    for decision in decisions:
        if not 0 <= decision.candidate_index < num_candidates:
            logger.warning(
                "Ignoring a decision for unknown candidate %s.",
                decision.candidate_index,
            )
            continue

        if decision.duplicate_of not in thread_ids:
            logger.warning(
                "Ignoring a decision naming unknown thread %s.", decision.duplicate_of
            )
            continue

        valid_decisions.setdefault(decision.candidate_index, decision)

    return valid_decisions
