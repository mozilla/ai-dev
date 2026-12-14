# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""What has already been said on a revision, grouped into inline threads."""

import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum

from bugbug.tools.code_review.prompts import (
    TEMPLATE_REVIEW_REPLY,
    TEMPLATE_REVIEW_STATE,
    TEMPLATE_REVIEW_THREAD,
)
from bugbug.tools.core.data_types import CommentCategory
from bugbug.tools.core.platforms.phabricator import (
    TRUSTED_BOT_PHIDS,
    PhabricatorComment,
    PhabricatorInlineComment,
    PhabricatorPatch,
)

logger = logging.getLogger(__name__)


class ThreadAuthorKind(StrEnum):
    """Who wrote a comment in a review thread."""

    REVIEW_HELPER = "review_helper"
    HUMAN = "human"


class ThreadStatus(StrEnum):
    """Where a review thread stands, as shown to the review agent."""

    OPEN = "open"
    DONE = "done"
    DECLINED = "declined"


@dataclass(frozen=True)
class ThreadFeedback:
    """The thumbs left on a Review Helper comment."""

    thumbs_up: int = 0

    thumbs_down: int = 0


@dataclass(frozen=True)
class ThreadReply:
    """A reply in a review thread."""

    author_phid: str

    author_kind: ThreadAuthorKind

    # Redacted when the author is untrusted.
    content: str


@dataclass(frozen=True)
class ReviewThread:
    """One inline thread on the revision, with its replies folded in."""

    # The Phabricator id of the thread's first comment, which is the
    # `platform_comment_id` of a Review Helper comment.
    comment_id: int

    comment_phid: str

    # The diff the thread was started on, which may be older than the one reviewed.
    diff_id: int

    filename: str

    start_line: int

    end_line: int

    # `None` when Phabricator does not say which side of the diff the thread is on.
    on_removed_code: bool | None

    author_phid: str

    author_kind: ThreadAuthorKind

    # Redacted when the author is untrusted.
    content: str

    # Whether any comment in the thread is marked done.
    is_done: bool

    replies: tuple[ThreadReply, ...]

    # The code the thread is anchored to, read from `diff_id`, so it can be
    # matched without relying on line numbers. `None` when the file is unavailable.
    anchor_text: str | None = None

    # Only Review Helper comments collect thumbs.
    feedback: ThreadFeedback = field(default_factory=ThreadFeedback)

    # The category Review Helper gave the comment, when it is known.
    category: CommentCategory | None = None

    @property
    def status(self) -> ThreadStatus:
        """Where the thread stands, read from thumbs and the done flag, not from text.

        A Review Helper thread with more thumbs down than up was declined.
        """
        if self.feedback.thumbs_down > self.feedback.thumbs_up:
            return ThreadStatus.DECLINED

        if self.is_done:
            return ThreadStatus.DONE

        return ThreadStatus.OPEN

    @property
    def is_scope_comment(self) -> bool:
        """Whether this is Review Helper's suggestion to split the patch."""
        return (
            self.author_kind is ThreadAuthorKind.REVIEW_HELPER
            and self.category is CommentCategory.SCOPE
        )


@dataclass(frozen=True)
class ReviewState:
    """The inline threads on a revision, oldest first, as context for a review run."""

    threads: tuple[ReviewThread, ...]

    def to_prompt(self) -> str:
        """Render the threads for the review agent, or nothing when there are none."""
        if not self.threads:
            return ""

        return TEMPLATE_REVIEW_STATE.format(
            threads="\n".join(format_review_thread(thread) for thread in self.threads)
        )


async def build_review_state(
    patch: PhabricatorPatch,
    include_human_comments: bool,
    feedback: Mapping[int, ThreadFeedback] | None = None,
    categories: Mapping[int, CommentCategory] | None = None,
) -> ReviewState:
    """Build the review state of the revision `patch` belongs to.

    When `include_human_comments` is `False`, only Review Helper's own comments
    are kept, so no text written by a person reaches a prompt. `feedback` and
    `categories` map a Review Helper comment's Phabricator id to its thumbs and
    category.
    """
    logger.debug("Loading the comments on %s.", patch.display_id)
    comments = await patch.get_sanitized_comments()

    threads = group_inline_threads(comments, include_human_comments)

    logger.debug("Reading the anchor text of %s threads.", len(threads))
    threads = await attach_anchor_text(patch, threads)
    threads = attach_feedback(threads, feedback or {})
    threads = attach_categories(threads, categories or {})

    logger.info(
        "Built a review state with %s threads for %s.", len(threads), patch.display_id
    )
    return ReviewState(threads=tuple(threads))


def group_inline_threads(
    comments: Iterable[PhabricatorComment],
    include_human_comments: bool,
) -> list[ReviewThread]:
    """Group inline comments, oldest first, into threads.

    The done flag is read from every comment in a thread, including replies
    whose text is left out.
    """
    roots: dict[str, tuple[PhabricatorInlineComment, ThreadAuthorKind]] = {}
    root_phid_of: dict[str, str] = {}
    replies: defaultdict[str, list[ThreadReply]] = defaultdict(list)
    done_root_phids: set[str] = set()

    for comment in comments:
        if not isinstance(comment, PhabricatorInlineComment):
            continue

        author_kind = included_author_kind(comment, include_human_comments)

        if comment.reply_to_phid is None:
            if author_kind is None:
                continue
            roots[comment.phid] = (comment, author_kind)
            root_phid = comment.phid
        else:
            parent_root_phid = root_phid_of.get(comment.reply_to_phid)
            if parent_root_phid is None:
                logger.debug(
                    "Skipping reply %s to a thread that is not kept.", comment.id
                )
                continue
            root_phid = parent_root_phid
            if author_kind is not None:
                replies[root_phid].append(
                    ThreadReply(
                        author_phid=comment.author_phid,
                        author_kind=author_kind,
                        content=comment.content,
                    )
                )

        root_phid_of[comment.phid] = root_phid
        if comment.is_done:
            done_root_phids.add(root_phid)

    return [
        ReviewThread(
            comment_id=root.id,
            comment_phid=root.phid,
            diff_id=root.diff_id,
            filename=root.filename,
            start_line=root.start_line,
            end_line=root.end_line,
            on_removed_code=root.on_removed_code,
            author_phid=root.author_phid,
            author_kind=author_kind,
            content=root.content,
            is_done=root_phid in done_root_phids,
            replies=tuple(replies[root_phid]),
        )
        for root_phid, (root, author_kind) in roots.items()
    ]


def included_author_kind(
    comment: PhabricatorInlineComment, include_human_comments: bool
) -> ThreadAuthorKind | None:
    """Classify a comment's author, or return `None` if its text is left out.

    Comments from bots other than Review Helper are always left out.
    """
    if comment.is_review_helper:
        return ThreadAuthorKind.REVIEW_HELPER

    if comment.author_phid in TRUSTED_BOT_PHIDS or not include_human_comments:
        return None

    return ThreadAuthorKind.HUMAN


async def attach_anchor_text(
    patch: PhabricatorPatch, threads: list[ReviewThread]
) -> list[ReviewThread]:
    """Read the code each thread is anchored to, from the diff it was left on."""
    diff_patches: dict[int, PhabricatorPatch] = {patch.diff_id: patch}
    file_texts: dict[tuple[int, str, bool], str | None] = {}

    anchored_threads = []
    for thread in threads:
        on_removed_code = bool(thread.on_removed_code)
        file_key = (thread.diff_id, thread.filename, on_removed_code)
        if file_key not in file_texts:
            if thread.diff_id not in diff_patches:
                diff_patch = PhabricatorPatch(
                    revision_id=patch.revision_id, diff_id=thread.diff_id
                )
                await diff_patch.load()
                diff_patches[thread.diff_id] = diff_patch
            file_texts[file_key] = await read_diff_file(
                diff_patches[thread.diff_id], thread.filename, on_removed_code
            )

        file_text = file_texts[file_key]
        anchor_text = (
            None
            if file_text is None
            else "\n".join(
                file_text.splitlines()[thread.start_line - 1 : thread.end_line]
            )
        )
        anchored_threads.append(replace(thread, anchor_text=anchor_text))

    return anchored_threads


async def read_diff_file(
    diff_patch: PhabricatorPatch, filename: str, on_removed_code: bool
) -> str | None:
    """Read a file as of a diff, before it when `on_removed_code` is `True`."""
    try:
        if on_removed_code:
            return await diff_patch.get_old_file(filename)
        return await diff_patch.get_new_file(filename)
    except FileNotFoundError, ValueError:
        logger.warning("Could not read %s from diff %s.", filename, diff_patch.diff_id)
        return None


def attach_feedback(
    threads: list[ReviewThread], feedback: Mapping[int, ThreadFeedback]
) -> list[ReviewThread]:
    """Attach the thumbs left on each Review Helper thread's first comment."""
    return [
        replace(thread, feedback=feedback[thread.comment_id])
        if thread.author_kind is ThreadAuthorKind.REVIEW_HELPER
        and thread.comment_id in feedback
        else thread
        for thread in threads
    ]


def attach_categories(
    threads: list[ReviewThread], categories: Mapping[int, CommentCategory]
) -> list[ReviewThread]:
    """Attach the category of each Review Helper thread's first comment."""
    return [
        replace(thread, category=categories[thread.comment_id])
        if thread.author_kind is ThreadAuthorKind.REVIEW_HELPER
        and thread.comment_id in categories
        else thread
        for thread in threads
    ]


def format_review_thread(thread: ReviewThread) -> str:
    """Render one review thread, with its replies, for the review agent."""
    return TEMPLATE_REVIEW_THREAD.format(
        filename=thread.filename,
        start_line=thread.start_line,
        end_line=thread.end_line,
        author_kind=thread.author_kind,
        status=thread.status,
        anchor_text=thread.anchor_text or "(unavailable)",
        content=thread.content,
        replies="".join(
            TEMPLATE_REVIEW_REPLY.format(
                author_kind=reply.author_kind, content=reply.content
            )
            for reply in thread.replies
        ),
    )
