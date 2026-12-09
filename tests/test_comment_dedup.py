import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bugbug.tools.code_review.data_types import GeneratedReviewComment
from bugbug.tools.code_review.review_state import (
    ReviewState,
    ReviewThread,
    ThreadAuthorKind,
    ThreadReply,
)
from bugbug.tools.core.data_types import CommentCategory, CommentSeverity

pytest.importorskip("langchain")

from bugbug.tools.comment_dedup.agent import (  # noqa: E402
    CommentDedupTool,
    DedupDecision,
    DedupResponse,
    format_thread,
    validate_decisions,
)


def make_candidate(comment: str, code_line: int = 1) -> GeneratedReviewComment:
    return GeneratedReviewComment(
        file="f.txt",
        code_line=code_line,
        comment=comment,
        explanation="",
        order=1,
        severity=CommentSeverity.MAJOR,
        category=CommentCategory.CORRECTNESS,
    )


def make_thread(comment_id: int, **overrides) -> ReviewThread:
    thread = ReviewThread(
        comment_id=comment_id,
        comment_phid=f"PHID-XCMT-{comment_id}",
        diff_id=100,
        filename="f.txt",
        start_line=1,
        end_line=1,
        on_removed_code=False,
        author_phid="PHID-USER-reviewhelper",
        author_kind=ThreadAuthorKind.REVIEW_HELPER,
        content="Check for `None`.",
        is_done=False,
        replies=(),
        anchor_text="a",
    )
    return replace(thread, **overrides)


def make_tool(decisions: list[DedupDecision]) -> CommentDedupTool:
    tool = CommentDedupTool.__new__(CommentDedupTool)
    tool.target_software = "Mozilla Firefox"
    tool.agent = MagicMock()
    tool.agent.ainvoke = AsyncMock(
        return_value={"structured_response": DedupResponse(decisions=decisions)}
    )
    return tool


def test_run_returns_decisions_for_duplicates() -> None:
    decision = DedupDecision(candidate_index=1, duplicate_of=7)
    tool = make_tool([decision])
    review_state = ReviewState(threads=(make_thread(7),))

    decisions = asyncio.run(
        tool.run(
            [make_candidate("New issue."), make_candidate("Check for None.")],
            review_state,
        )
    )

    assert decisions == {1: decision}, (
        "The gate should return the model's decision keyed by candidate index."
    )
    prompt = tool.agent.ainvoke.await_args.args[0]["messages"][0].content
    assert '<thread id="7"' in prompt, "The prompt should list the threads by id."
    assert '<candidate index="1"' in prompt, (
        "The prompt should list the candidates by index."
    )


def test_run_skips_the_model_without_threads_or_candidates() -> None:
    tool = make_tool([])

    without_threads = asyncio.run(
        tool.run([make_candidate("Issue.")], ReviewState(threads=()))
    )
    without_candidates = asyncio.run(
        tool.run([], ReviewState(threads=(make_thread(7),)))
    )

    assert without_threads == {} and without_candidates == {}, (
        "Nothing can be a duplicate without both threads and candidates."
    )
    tool.agent.ainvoke.assert_not_awaited()


def test_validate_decisions_ignores_unknown_candidates_and_threads() -> None:
    decisions = [
        DedupDecision(candidate_index=5, duplicate_of=7),
        DedupDecision(candidate_index=0, duplicate_of=99),
        DedupDecision(candidate_index=1, duplicate_of=7),
        DedupDecision(candidate_index=1, duplicate_of=8),
    ]

    valid_decisions = validate_decisions(decisions, num_candidates=2, thread_ids={7, 8})

    assert valid_decisions == {1: decisions[2]}, (
        "Decisions for unknown candidates or threads should be ignored, and the "
        "first decision per candidate kept."
    )


def test_format_thread_includes_status_anchor_and_replies() -> None:
    thread = make_thread(
        7,
        is_done=True,
        anchor_text=None,
        replies=(
            ThreadReply(
                author_phid="PHID-USER-human",
                author_kind=ThreadAuthorKind.HUMAN,
                content="Fixed.",
            ),
        ),
    )

    formatted = format_thread(thread)

    assert 'status="done"' in formatted, "A done thread should say so."
    assert "(unavailable)" in formatted, "A missing anchor text should be marked."
    assert '<reply author="human">\nFixed.\n</reply>' in formatted, (
        "Replies should be listed with their author kind."
    )
