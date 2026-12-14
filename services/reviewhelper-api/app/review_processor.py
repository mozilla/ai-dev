import logging
from collections import Counter
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Collection, Iterable

import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database.models import Feedback, GeneratedComment, ReviewRequest
from app.enums import CommentDisposition, FeedbackType, Platform
from bugbug.tools.code_review.review_state import (
    ReviewState,
    ThreadAuthorKind,
    ThreadFeedback,
    build_review_state,
)
from bugbug.tools.core.data_types import (
    CommentCategory,
    CommentSeverity,
    InlineComment,
)
from bugbug.tools.core.exceptions import LargeDiffError, RecursionLimitError
from bugbug.tools.core.platforms.phabricator import (
    PhabricatorPatch,
    create_inline_comment,
    create_revision_comment,
)

logger = logging.getLogger(__name__)

# phab-bot can take longer than five minutes to make a revision public.
# The worker returns 409 during this window so Cloud Tasks retries the original
# task using the queue's exponential backoff. On the first attempt after the
# deadline, a still-private revision fails permanently; failed rows stay intact.
VISIBILITY_TIMEOUT = timedelta(minutes=30)


@dataclass(frozen=True)
class StoredThreadData:
    """What the database knows about Review Helper comments posted on a revision."""

    # Thumbs per comment, keyed by Phabricator comment id.
    feedback: Mapping[int, ThreadFeedback] = field(default_factory=dict)

    # Category per comment, keyed by Phabricator comment id.
    categories: Mapping[int, CommentCategory] = field(default_factory=dict)


class ReviewProcessingError(Exception):
    """Custom exception for permanent errors during review processing that should not trigger retries."""


class RevisionNotYetPublicError(Exception):
    """The revision is not yet public but was recently created.

    This is a transient error — Cloud Tasks should retry after backoff.
    """


@cache
def get_code_review_tool():
    from bugbug.tools.code_review import CodeReviewTool

    if settings.dedup_gate_enabled:
        return CodeReviewTool.create(todo_enabled=settings.todo_enabled)

    logger.debug("The de-duplication gate is disabled, so its tool is not created.")
    return CodeReviewTool.create(
        todo_enabled=settings.todo_enabled, comment_deduplicator=None
    )


async def process_review(
    review_request: ReviewRequest,
    stored_threads: StoredThreadData,
) -> tuple[list[GeneratedComment], str, str, dict]:
    """Process a review request and generate comments.

    Args:
        review_request: The review request to process.
        stored_threads: The thumbs and categories of Review Helper comments on
            the revision.

    Returns:
        A tuple of (generated comments, patch summary, general comment, review
        details).
    """
    logger.info(
        "Processing review request %s for platform %s",
        review_request.id,
        review_request.platform,
    )

    if review_request.platform == Platform.PHABRICATOR:
        patch = PhabricatorPatch(
            revision_id=review_request.revision_id, diff_id=review_request.diff_id
        )
    else:
        raise ValueError(f"Unsupported platform: {review_request.platform}")

    if not await patch.is_accessible() or not patch.is_public():
        age = datetime.now(UTC) - review_request.created_at
        if age < VISIBILITY_TIMEOUT:
            raise RevisionNotYetPublicError(
                f"Revision D{review_request.revision_id} is not public. "
                "But the review request was created recently, so this may be a visibility delay."
            )

        raise ReviewProcessingError(
            "Unable to access the revision. This may be because "
            "the revision is private or has restricted visibility."
        )

    review_state = await load_review_state(patch, stored_threads)

    tool = get_code_review_tool()

    try:
        result = await tool.run(
            patch, review_state=review_state if settings.dedup_gate_enabled else None
        )
    except LargeDiffError as e:
        raise ReviewProcessingError(
            "The diff size exceeds the current processing limits."
        ) from e
    except RecursionLimitError as e:
        raise ReviewProcessingError(
            "Review Helper could not complete the review within the configured agent step limit."
        ) from e

    generated_comments = [
        build_generated_comment(review_request.id, comment)
        for comment in result.review_comments
    ] + [
        build_generated_comment(
            review_request.id, duplicate.comment, duplicate_of=duplicate.duplicate_of
        )
        for duplicate in result.duplicate_comments
    ]

    return (
        generated_comments,
        result.patch_summary,
        result.general_comment,
        {**result.details, "review_state": summarize_review_state(review_state)},
    )


async def load_review_state(
    patch: PhabricatorPatch, stored_threads: StoredThreadData
) -> ReviewState | None:
    """Build the revision's review state, or return `None` when it is disabled.

    When the de-duplication gate is off, nothing depends on the state, so a
    failure to build it is logged rather than failing the review.
    """
    if not settings.review_state_enabled:
        logger.debug("The review state is disabled, skipping it.")
        return None

    try:
        return await build_review_state(
            patch,
            include_human_comments=settings.review_state_include_human_comments,
            feedback=stored_threads.feedback,
            categories=stored_threads.categories,
        )
    except Exception:
        if settings.dedup_gate_enabled:
            raise
        logger.exception("Could not build the review state for %s.", patch.display_id)
        return None


def summarize_review_state(review_state: ReviewState | None) -> dict | None:
    """Summarize the review state for the request's details."""
    if review_state is None:
        return None

    threads = review_state.threads
    return {
        "threads": len(threads),
        "review_helper_threads": sum(
            thread.author_kind is ThreadAuthorKind.REVIEW_HELPER for thread in threads
        ),
        "done_threads": sum(thread.is_done for thread in threads),
        "threads_without_anchor_text": sum(
            thread.anchor_text is None for thread in threads
        ),
    }


async def load_stored_thread_data(
    db: AsyncSession, review_request: ReviewRequest
) -> StoredThreadData:
    """Load the thumbs and categories of Review Helper comments on the revision.

    Nothing is loaded when the review state is disabled.
    """
    if not settings.review_state_enabled:
        return StoredThreadData()

    return StoredThreadData(
        feedback=await load_thread_feedback(db, review_request),
        categories=await load_thread_categories(db, review_request),
    )


async def load_thread_categories(
    db: AsyncSession, review_request: ReviewRequest
) -> dict[int, CommentCategory]:
    """Return the category of each Review Helper comment posted on the revision."""
    stmt = (
        select(GeneratedComment.platform_comment_id, GeneratedComment.category)
        .join(ReviewRequest, ReviewRequest.id == GeneratedComment.review_request_id)
        .where(
            ReviewRequest.platform == review_request.platform,
            ReviewRequest.revision_id == review_request.revision_id,
            GeneratedComment.platform_comment_id.is_not(None),
            GeneratedComment.category.is_not(None),
        )
    )
    rows = (await db.execute(stmt)).all()
    return {comment_id: category for comment_id, category in rows}


async def load_thread_feedback(
    db: AsyncSession, review_request: ReviewRequest
) -> dict[int, ThreadFeedback]:
    """Count the thumbs on each Review Helper comment posted on the request's revision.

    The result is keyed by the comment's Phabricator id.
    """
    stmt = (
        select(
            GeneratedComment.platform_comment_id,
            Feedback.feedback_type,
            func.count(),
        )
        .join(Feedback, Feedback.generated_comment_id == GeneratedComment.id)
        .join(ReviewRequest, ReviewRequest.id == GeneratedComment.review_request_id)
        .where(
            ReviewRequest.platform == review_request.platform,
            ReviewRequest.revision_id == review_request.revision_id,
            GeneratedComment.platform_comment_id.is_not(None),
        )
        .group_by(GeneratedComment.platform_comment_id, Feedback.feedback_type)
    )
    rows = (await db.execute(stmt)).all()
    return count_thread_feedback(rows)


def count_thread_feedback(
    rows: Iterable[tuple[int, FeedbackType, int]],
) -> dict[int, ThreadFeedback]:
    """Fold `(comment id, feedback type, count)` rows into thumbs per comment."""
    thumbs_up: Counter[int] = Counter()
    thumbs_down: Counter[int] = Counter()
    for comment_id, feedback_type, count in rows:
        if feedback_type is FeedbackType.UP:
            thumbs_up[comment_id] += count
        else:
            thumbs_down[comment_id] += count

    return {
        comment_id: ThreadFeedback(
            thumbs_up=thumbs_up[comment_id], thumbs_down=thumbs_down[comment_id]
        )
        for comment_id in thumbs_up.keys() | thumbs_down.keys()
    }


def build_generated_comment(
    review_request_id: int, comment: InlineComment, duplicate_of: int | None = None
) -> GeneratedComment:
    """Build the database row for an inline comment produced by the review tool.

    A comment with `duplicate_of` was dropped by the de-duplication gate.
    """
    return GeneratedComment(
        review_request_id=review_request_id,
        file_path=comment.filename,
        line_start=comment.start_line,
        line_end=comment.end_line,
        on_new=not comment.on_removed_code,
        content=comment.content,
        severity=comment.severity,
        category=comment.category,
        details=comment.details,
        disposition=(
            CommentDisposition.POSTED
            if duplicate_of is None
            else CommentDisposition.DROPPED_DUPLICATE
        ),
        duplicate_of_id=duplicate_of,
    )


def submit_review_to_platform(
    review_request: ReviewRequest, generated_comments: Iterable[GeneratedComment]
) -> AsyncIterator[tuple[GeneratedComment, int]]:
    """Submit generated comments to the appropriate platform.

    Args:
        review_request: The review request associated with the comments.
        generated_comments: The comments to submit.

    Returns:
        An async iterator of tuples containing the generated comment and the
        inline comment ID assigned by the platform.
    """
    if review_request.platform == Platform.PHABRICATOR:
        return _submit_review_to_phabricator(review_request, generated_comments)
    else:
        raise ValueError(f"Unsupported platform: {review_request.platform}")


async def _submit_review_to_phabricator(
    review_request: ReviewRequest, generated_comments: Collection[GeneratedComment]
) -> AsyncIterator[tuple[GeneratedComment, int]]:
    """Submit generated comments to Phabricator, leaving out dropped duplicates."""
    generated_comments = [
        comment
        for comment in generated_comments
        if comment.disposition is not CommentDisposition.DROPPED_DUPLICATE
    ]

    for comment in generated_comments:
        if comment.platform_comment_id:
            # This could happen if the submission process is retried after a
            # failure in the middle of submitting comments.
            logger.info(
                "Comment %s already has a platform comment ID: %s. Skipping submission.",
                comment.id,
                comment.platform_comment_id,
            )
            continue

        inline_comment_id = await create_inline_comment(
            revision_id=review_request.revision_id,
            diff_id=review_request.diff_id,
            file_path=comment.file_path,
            is_new_file=comment.on_new,
            line_number=comment.line_start,
            line_length=comment.line_end - comment.line_start,
            content=format_inline_comment_content(comment),
        )

        # We yield here to allow the caller to save the platform comment id to
        # the database.
        yield comment, inline_comment_id

    is_first_review = await review_request.is_first_published_review()

    await create_revision_comment(
        review_request.revision_id,
        message=create_main_review_comment(
            review_request,
            generated_comments,
            include_feedback_note=is_first_review,
        ),
    )


def format_inline_comment_content(comment: GeneratedComment) -> str:
    """Return the inline comment text to post, with severity frontmatter if enabled.

    The stored `content` stays raw so the frontmatter does not leak into
    comment examples or matching.
    """
    if not settings.severity_frontmatter_enabled or comment.severity is None:
        return comment.content

    # `safe_dump` can't represent `StrEnum` members, so dump their values.
    metadata = {
        key: str(value)
        for key, value in (
            ("severity", comment.severity),
            ("category", comment.category),
        )
        if value is not None
    }
    frontmatter = yaml.safe_dump({"reviewhelper": metadata}, sort_keys=False)
    return f"---\n{frontmatter}---\n{comment.content}"


def create_main_review_comment(
    review_request: ReviewRequest,
    generated_comments: Collection[GeneratedComment],
    include_feedback_note: bool = True,
) -> str:
    """Create the main review comment that summarizes the review results."""
    diff_url = f"{settings.phabricator_url}/D{review_request.revision_id}?id={review_request.diff_id}"
    parts = [f"(Reviewing [Diff {review_request.diff_id}]({diff_url}))"]

    if review_request.general_comment:
        parts.append(review_request.general_comment)

    severity_summary = summarize_severities(generated_comments)
    if severity_summary:
        parts.append(f"**Findings:** {severity_summary}")

    if generated_comments and include_feedback_note:
        if review_request.general_comment:
            parts.append("\n---\n")
        parts.append(
            "(NOTE) Please use {icon thumbs-up} / {icon thumbs-down} reactions on inline comments to provide feedback. "
            "This will have a significant impact on the quality of future reviews."
        )

    return "\n".join(parts)


def summarize_severities(generated_comments: Iterable[GeneratedComment]) -> str:
    """Summarize comment counts per severity, e.g. "1 critical · 2 nits".

    Severities without comments are omitted, and an empty string is returned
    when no comment has a severity.
    """
    counts = Counter(
        comment.severity
        for comment in generated_comments
        if comment.severity is not None
    )

    summary_parts = []
    for severity in CommentSeverity:
        count = counts[severity]
        if not count:
            continue
        label = (
            f"{severity}s"
            if severity == CommentSeverity.NIT and count > 1
            else severity
        )
        summary_parts.append(f"{count} {label}")

    return " · ".join(summary_parts)
