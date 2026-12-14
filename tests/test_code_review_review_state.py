import asyncio
from dataclasses import replace
from typing import cast
from unittest.mock import AsyncMock

from bugbug.tools.code_review import review_state as review_state_module
from bugbug.tools.code_review.review_state import (
    ReviewState,
    ThreadAuthorKind,
    ThreadFeedback,
    ThreadStatus,
    attach_anchor_text,
    attach_categories,
    attach_feedback,
    build_review_state,
    group_inline_threads,
)
from bugbug.tools.core.data_types import CommentCategory
from bugbug.tools.core.platforms import phabricator as phab_platform

HUMAN_PHID = "PHID-USER-human"


def make_inline(
    comment_id: int,
    content: str,
    author_phid: str = HUMAN_PHID,
    reply_to_phid: str | None = None,
    is_done: bool = False,
    diff_id: int = 100,
    path: str = "dom/base/Element.cpp",
    is_new_file: bool = True,
) -> phab_platform.PhabricatorInlineComment:
    return phab_platform.PhabricatorInlineComment(
        {
            "id": comment_id,
            "type": "inline",
            "authorPHID": author_phid,
            "comments": [
                {
                    "id": comment_id,
                    "phid": f"PHID-XCMT-{comment_id}",
                    "dateCreated": comment_id,
                    "dateModified": comment_id,
                    "removed": False,
                    "content": {"raw": content},
                }
            ],
            "fields": {
                "diff": {"id": diff_id},
                "path": path,
                "line": 10,
                "length": 2,
                "replyToCommentPHID": reply_to_phid,
                "isDone": is_done,
                "isNewFile": is_new_file,
            },
        }
    )


def make_general(comment_id: int) -> phab_platform.PhabricatorGeneralComment:
    return phab_platform.PhabricatorGeneralComment(
        {
            "id": comment_id,
            "type": "comment",
            "authorPHID": HUMAN_PHID,
            "comments": [
                {
                    "id": comment_id,
                    "phid": f"PHID-XCMT-{comment_id}",
                    "dateCreated": comment_id,
                    "dateModified": comment_id,
                    "content": {"raw": "A general comment."},
                }
            ],
        }
    )


class FakeDiffPatch:
    """A stand-in for `PhabricatorPatch` that serves files from memory."""

    def __init__(
        self,
        diff_id: int,
        revision_id: int = 1,
        new_files: dict[str, str] | None = None,
        old_files: dict[str, str] | None = None,
        comments: list[phab_platform.PhabricatorComment] | None = None,
    ):
        self.diff_id = diff_id
        self.revision_id = revision_id
        self.display_id = f"D{revision_id}"
        self.new_files = new_files or {}
        self.old_files = old_files or {}
        self.comments = comments or []
        self.load = AsyncMock()

    async def get_sanitized_comments(self) -> list[phab_platform.PhabricatorComment]:
        return self.comments

    async def get_new_file(self, filename: str) -> str:
        if filename not in self.new_files:
            raise FileNotFoundError(filename)
        return self.new_files[filename]

    async def get_old_file(self, filename: str) -> str:
        if filename not in self.old_files:
            raise FileNotFoundError(filename)
        return self.old_files[filename]


FILE_TEXT = "".join(f"line {line_number}\n" for line_number in range(1, 21))


def test_replies_are_folded_into_their_thread() -> None:
    comments = [
        make_inline(1, "Bot comment.", author_phid=phab_platform.REVIEWHELPER_PHID),
        make_inline(2, "Reply.", reply_to_phid="PHID-XCMT-1"),
        make_inline(3, "Reply to the reply.", reply_to_phid="PHID-XCMT-2"),
        make_general(4),
    ]

    threads = group_inline_threads(comments, include_human_comments=True)

    assert len(threads) == 1, "Replies and general comments should not start threads."
    (thread,) = threads
    assert thread.comment_id == 1, "The thread should be keyed by its first comment."
    assert thread.author_kind is ThreadAuthorKind.REVIEW_HELPER, (
        "A thread started by the bot should be Review Helper's."
    )
    assert [reply.content for reply in thread.replies] == [
        "Reply.",
        "Reply to the reply.",
    ], "Nested replies should be folded into the thread in order."
    assert (thread.start_line, thread.end_line) == (10, 11), (
        "The thread should keep the line range of its first comment."
    )


def test_thread_is_done_when_any_comment_is_done() -> None:
    comments = [
        make_inline(1, "Bot comment.", author_phid=phab_platform.REVIEWHELPER_PHID),
        make_inline(2, "Fixed.", reply_to_phid="PHID-XCMT-1", is_done=True),
        make_inline(3, "Human comment."),
    ]

    threads = group_inline_threads(comments, include_human_comments=False)

    (thread,) = threads
    assert thread.is_done, (
        "A thread should be done when a reply is done, even if the reply text is "
        "left out."
    )
    assert thread.replies == (), (
        "Human replies should be left out when `include_human_comments` is `False`."
    )


def test_human_threads_follow_include_human_comments() -> None:
    comments = [
        make_inline(1, "Bot comment.", author_phid=phab_platform.REVIEWHELPER_PHID),
        make_inline(2, "Human comment."),
        make_inline(3, "Reply to the human.", reply_to_phid="PHID-XCMT-2"),
    ]

    with_humans = group_inline_threads(comments, include_human_comments=True)
    without_humans = group_inline_threads(comments, include_human_comments=False)

    assert [thread.author_kind for thread in with_humans] == [
        ThreadAuthorKind.REVIEW_HELPER,
        ThreadAuthorKind.HUMAN,
    ], "Human threads should be kept when `include_human_comments` is `True`."
    assert [thread.comment_id for thread in without_humans] == [1], (
        "Only Review Helper threads should be kept when `include_human_comments` "
        "is `False`."
    )


def test_threads_from_other_bots_are_left_out() -> None:
    comments = [
        make_inline(1, "Static analysis.", author_phid=phab_platform.REVIEWBOT_PHID),
        make_inline(
            2,
            f"Legacy.\n\n{phab_platform.GENERATED_COMMENT_MARKER} a reviewer.",
            author_phid=phab_platform.REVIEWBOT_PHID,
        ),
    ]

    threads = group_inline_threads(comments, include_human_comments=True)

    assert [thread.comment_id for thread in threads] == [2], (
        "Only legacy Review Helper comments should be kept from other bot accounts."
    )


def test_build_review_state_uses_sanitized_comments() -> None:
    patch = FakeDiffPatch(
        diff_id=100,
        new_files={"dom/base/Element.cpp": ""},
        comments=[make_inline(1, phab_platform.UNTRUSTED_CONTENT_REDACTED)],
    )

    review_state = asyncio.run(
        build_review_state(
            cast(phab_platform.PhabricatorPatch, patch), include_human_comments=True
        )
    )

    (thread,) = review_state.threads
    assert thread.content == phab_platform.UNTRUSTED_CONTENT_REDACTED, (
        "The review state should be built from the sanitized comments."
    )


def test_anchor_text_is_read_from_the_diff_the_thread_was_left_on(
    monkeypatch,
) -> None:
    current_patch = FakeDiffPatch(diff_id=200, new_files={"current.cpp": FILE_TEXT})
    older_patch = FakeDiffPatch(diff_id=100, old_files={"older.cpp": FILE_TEXT})
    created_patches = []

    def make_patch(revision_id: int, diff_id: int) -> FakeDiffPatch:
        assert (revision_id, diff_id) == (1, 100), (
            "Only the older diff should be loaded, from the same revision."
        )
        created_patches.append(older_patch)
        return older_patch

    monkeypatch.setattr(review_state_module, "PhabricatorPatch", make_patch)
    threads = group_inline_threads(
        [
            make_inline(1, "On the current diff.", diff_id=200, path="current.cpp"),
            make_inline(
                2, "On removed code.", diff_id=100, path="older.cpp", is_new_file=False
            ),
            make_inline(3, "Same file again.", diff_id=100, path="older.cpp"),
            make_inline(4, "Missing file.", diff_id=200, path="missing.cpp"),
        ],
        include_human_comments=True,
    )

    anchored = asyncio.run(
        attach_anchor_text(cast(phab_platform.PhabricatorPatch, current_patch), threads)
    )

    assert anchored[0].anchor_text == "line 10\nline 11", (
        "The anchor text should be the thread's lines from its own diff."
    )
    assert anchored[1].anchor_text == "line 10\nline 11", (
        "A thread on removed code should read the file from before the diff."
    )
    assert anchored[2].anchor_text is None, (
        "A thread on the new side should not read the file from before the diff."
    )
    assert anchored[3].anchor_text is None, (
        "A file that cannot be read should leave the anchor text empty."
    )
    assert created_patches == [older_patch], (
        "Each older diff should be loaded once and reused."
    )
    older_patch.load.assert_awaited_once()


def test_feedback_is_attached_to_review_helper_threads() -> None:
    threads = group_inline_threads(
        [
            make_inline(1, "Bot comment.", author_phid=phab_platform.REVIEWHELPER_PHID),
            make_inline(2, "Human comment."),
            make_inline(3, "Unrated.", author_phid=phab_platform.REVIEWHELPER_PHID),
        ],
        include_human_comments=True,
    )
    feedback = {
        1: ThreadFeedback(thumbs_up=1, thumbs_down=2),
        2: ThreadFeedback(thumbs_up=5),
    }

    rated = attach_feedback(threads, feedback)

    assert rated[0].feedback == ThreadFeedback(thumbs_up=1, thumbs_down=2), (
        "A Review Helper thread should carry the thumbs on its first comment."
    )
    assert rated[1].feedback == ThreadFeedback(), (
        "A human thread should not carry thumbs, even with a matching id."
    )
    assert rated[2].feedback == ThreadFeedback(), (
        "A Review Helper thread without thumbs should have none."
    )


def test_categories_mark_review_helper_scope_threads() -> None:
    threads = group_inline_threads(
        [
            make_inline(1, "Split this.", author_phid=phab_platform.REVIEWHELPER_PHID),
            make_inline(2, "Human comment."),
            make_inline(3, "Bug.", author_phid=phab_platform.REVIEWHELPER_PHID),
        ],
        include_human_comments=True,
    )
    categories = {
        1: CommentCategory.SCOPE,
        2: CommentCategory.SCOPE,
        3: CommentCategory.CORRECTNESS,
    }

    categorized = attach_categories(threads, categories)

    assert [thread.is_scope_comment for thread in categorized] == [
        True,
        False,
        False,
    ], "Only a Review Helper thread in the `scope` category is a scope comment."
    assert categorized[1].category is None, (
        "A human thread should not take a category, even with a matching id."
    )


def test_thread_status_reads_thumbs_and_done_flag() -> None:
    (thread,) = group_inline_threads(
        [make_inline(1, "Bot comment.", author_phid=phab_platform.REVIEWHELPER_PHID)],
        include_human_comments=True,
    )

    assert thread.status is ThreadStatus.OPEN, "A new thread should be open."
    assert replace(thread, is_done=True).status is ThreadStatus.DONE, (
        "A thread marked done should be done."
    )
    declined = replace(
        thread, is_done=True, feedback=ThreadFeedback(thumbs_up=1, thumbs_down=2)
    )
    assert declined.status is ThreadStatus.DECLINED, (
        "A thread with more thumbs down than up should be declined, even when done."
    )


def test_review_state_to_prompt_lists_threads() -> None:
    threads = group_inline_threads(
        [
            make_inline(1, "Bot comment.", author_phid=phab_platform.REVIEWHELPER_PHID),
            make_inline(2, "Agreed, keep it.", reply_to_phid="PHID-XCMT-1"),
        ],
        include_human_comments=True,
    )
    review_state = ReviewState(threads=(replace(threads[0], anchor_text="a = b"),))

    prompt = review_state.to_prompt()

    assert '<thread file="dom/base/Element.cpp" lines="10-11"' in prompt, (
        "Each thread should be listed with its file and lines."
    )
    assert 'author="review_helper" status="open"' in prompt, (
        "Each thread should say who started it and where it stands."
    )
    assert "<code>\na = b\n</code>" in prompt, "The anchored code should be shown."
    assert '<reply author="human">\nAgreed, keep it.\n</reply>' in prompt, (
        "Replies should be listed with their author kind."
    )


def test_empty_review_state_renders_nothing() -> None:
    assert ReviewState(threads=()).to_prompt() == "", (
        "A revision without threads should add nothing to the prompt."
    )
