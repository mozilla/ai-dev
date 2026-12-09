from unittest.mock import AsyncMock, MagicMock

import pytest
from app import review_processor
from app.config import Settings, settings
from app.database.models import ReviewRequest
from app.enums import CommentDisposition, FeedbackType, Platform
from app.review_processor import (
    build_generated_comment,
    count_thread_feedback,
    create_main_review_comment,
    format_inline_comment_content,
    summarize_severities,
)

from bugbug.tools.code_review.data_types import (
    CodeReviewToolResponse,
    DuplicateComment,
)
from bugbug.tools.code_review.review_state import (
    ReviewState,
    ReviewThread,
    ThreadAuthorKind,
    ThreadFeedback,
)
from bugbug.tools.core.data_types import (
    CommentCategory,
    CommentSeverity,
    InlineComment,
)


def make_inline_comment(**overrides) -> InlineComment:
    fields = {
        "filename": "dom/base/Document.cpp",
        "start_line": 42,
        "end_line": 42,
        "content": "Fix the null check.",
        "on_removed_code": False,
        "explanation": "The pointer can be null after `Reset`.",
        "order": 2,
        "severity": CommentSeverity.MAJOR,
        "category": CommentCategory.CORRECTNESS,
    }
    fields.update(overrides)
    return InlineComment(**fields)


def test_build_generated_comment_maps_inline_comment():
    generated_comment = build_generated_comment(7, make_inline_comment())

    assert generated_comment.review_request_id == 7, (
        "The row should belong to the given review request."
    )
    assert generated_comment.on_new is True, (
        "Comments on added code should be stored as `on_new`."
    )


def test_build_generated_comment_keeps_severity_fields():
    generated_comment = build_generated_comment(7, make_inline_comment())

    assert generated_comment.severity == CommentSeverity.MAJOR, (
        "The severity should be persisted."
    )
    assert generated_comment.category == CommentCategory.CORRECTNESS, (
        "The category should be persisted."
    )


def test_severity_frontmatter_enabled_by_default():
    assert Settings.model_fields["severity_frontmatter_enabled"].default is True, (
        "Severity frontmatter should be enabled by default."
    )


def test_format_inline_comment_content_adds_frontmatter(monkeypatch):
    monkeypatch.setattr(settings, "severity_frontmatter_enabled", True)
    generated_comment = build_generated_comment(7, make_inline_comment())

    assert format_inline_comment_content(generated_comment) == (
        "---\n"
        "reviewhelper:\n"
        "  severity: major\n"
        "  category: correctness\n"
        "---\n"
        "Fix the null check."
    ), "The comment should start with the `reviewhelper` frontmatter block."
    assert generated_comment.content == "Fix the null check.", (
        "The stored content should stay raw."
    )


def test_format_inline_comment_content_disabled(monkeypatch):
    monkeypatch.setattr(settings, "severity_frontmatter_enabled", False)
    generated_comment = build_generated_comment(7, make_inline_comment())

    assert format_inline_comment_content(generated_comment) == "Fix the null check.", (
        "Without the setting, the comment should be posted unchanged."
    )


def test_format_inline_comment_content_without_severity(monkeypatch):
    monkeypatch.setattr(settings, "severity_frontmatter_enabled", True)
    generated_comment = build_generated_comment(
        7, make_inline_comment(severity=None, category=None)
    )

    assert format_inline_comment_content(generated_comment) == "Fix the null check.", (
        "Comments without a severity should be posted unchanged."
    )


def make_generated_comments(*severities):
    return [
        build_generated_comment(7, make_inline_comment(severity=severity))
        for severity in severities
    ]


def test_summarize_severities_orders_and_pluralizes():
    generated_comments = make_generated_comments(
        CommentSeverity.NIT,
        CommentSeverity.CRITICAL,
        CommentSeverity.NIT,
        None,
    )

    assert summarize_severities(generated_comments) == "1 critical · 2 nits", (
        "Counts should be ordered by severity, skip empty severities and pluralize nits."
    )


def test_summarize_severities_without_severities():
    assert summarize_severities(make_generated_comments(None)) == "", (
        "No summary should be produced when no comment has a severity."
    )


def test_main_review_comment_includes_findings_summary():
    review_request = ReviewRequest(
        revision_id=284711, diff_id=1234567, general_comment="Looks sound."
    )
    generated_comments = make_generated_comments(
        CommentSeverity.MAJOR, CommentSeverity.MINOR
    )

    main_comment = create_main_review_comment(review_request, generated_comments)

    assert "Looks sound.\n**Findings:** 1 major · 1 minor\n" in main_comment, (
        "The findings summary should follow the general comment."
    )


@pytest.mark.asyncio
async def test_submit_review_to_phabricator_posts_through_async_helpers(monkeypatch):
    create_inline = AsyncMock(side_effect=[101, 102])
    create_comment = AsyncMock()
    monkeypatch.setattr(review_processor, "create_inline_comment", create_inline)
    monkeypatch.setattr(review_processor, "create_revision_comment", create_comment)

    review_request = ReviewRequest(
        platform=Platform.PHABRICATOR,
        revision_id=284711,
        diff_id=1234567,
        general_comment="ok",
    )
    review_request.is_first_published_review = AsyncMock(return_value=True)
    comments = make_generated_comments(CommentSeverity.MAJOR, CommentSeverity.MINOR)
    comments[0].platform_comment_id = 55  # already submitted, must be skipped

    submitted = [
        (comment, comment_id)
        async for comment, comment_id in review_processor.submit_review_to_platform(
            review_request, comments
        )
    ]

    assert submitted == [(comments[1], 101)]
    create_inline.assert_awaited_once()
    assert create_inline.await_args.kwargs["revision_id"] == 284711
    assert create_inline.await_args.kwargs["diff_id"] == 1234567
    create_comment.assert_awaited_once()
    assert create_comment.await_args.args == (284711,)
    assert "(Reviewing [Diff 1234567]" in create_comment.await_args.kwargs["message"]


def test_review_state_includes_human_comments_by_default():
    assert Settings.model_fields["review_state_include_human_comments"].default, (
        "Human comments should be in the review state unless switched off."
    )


def test_count_thread_feedback_folds_rows_per_comment():
    rows = [
        (101, FeedbackType.UP, 2),
        (101, FeedbackType.DOWN, 1),
        (102, FeedbackType.DOWN, 3),
    ]

    assert count_thread_feedback(rows) == {
        101: ThreadFeedback(thumbs_up=2, thumbs_down=1),
        102: ThreadFeedback(thumbs_up=0, thumbs_down=3),
    }, "Each comment's up and down counts should be folded into one entry."


@pytest.mark.asyncio
async def test_load_thread_feedback_counts_thumbs_for_the_revision():
    result = MagicMock()
    result.all.return_value = [(101, FeedbackType.UP, 1)]
    db = MagicMock(execute=AsyncMock(return_value=result))
    review_request = ReviewRequest(platform=Platform.PHABRICATOR, revision_id=284711)

    feedback = await review_processor.load_thread_feedback(db, review_request)

    assert feedback == {101: ThreadFeedback(thumbs_up=1)}, (
        "`load_thread_feedback` should return the thumbs per Phabricator comment id."
    )
    query = str(db.execute.await_args.args[0])
    assert "review_requests.revision_id" in query, (
        "The thumbs should be limited to the request's revision."
    )


def make_review_thread(**overrides) -> ReviewThread:
    fields = {
        "comment_id": 101,
        "comment_phid": "PHID-XCMT-101",
        "diff_id": 1234567,
        "filename": "dom/base/Document.cpp",
        "start_line": 42,
        "end_line": 42,
        "on_removed_code": False,
        "author_phid": "PHID-USER-reviewhelper",
        "author_kind": ThreadAuthorKind.REVIEW_HELPER,
        "content": "Fix the null check.",
        "is_done": False,
        "replies": (),
        "anchor_text": "if (!mNode) {",
    }
    fields.update(overrides)
    return ReviewThread(**fields)


def test_summarize_review_state_counts_threads():
    review_state = ReviewState(
        threads=(
            make_review_thread(is_done=True),
            make_review_thread(author_kind=ThreadAuthorKind.HUMAN, anchor_text=None),
        )
    )

    summary = review_processor.summarize_review_state(review_state)

    assert summary == {
        "threads": 2,
        "review_helper_threads": 1,
        "done_threads": 1,
        "threads_without_anchor_text": 1,
    }, "The summary should count the threads by kind, done state and anchor text."
    assert review_processor.summarize_review_state(None) is None, (
        "There is nothing to summarize without a review state."
    )


@pytest.mark.asyncio
async def test_load_review_state_uses_settings_and_stored_threads(monkeypatch):
    review_state = ReviewState(threads=())
    build_review_state = AsyncMock(return_value=review_state)
    monkeypatch.setattr(review_processor, "build_review_state", build_review_state)
    monkeypatch.setattr(settings, "review_state_include_human_comments", False)
    stored_threads = review_processor.StoredThreadData(
        feedback={101: ThreadFeedback(thumbs_up=1)},
        categories={101: CommentCategory.SCOPE},
    )

    loaded = await review_processor.load_review_state(MagicMock(), stored_threads)

    assert loaded is review_state, "The built review state should be returned."
    assert build_review_state.await_args.kwargs == {
        "include_human_comments": False,
        "feedback": stored_threads.feedback,
        "categories": stored_threads.categories,
    }, "The review state should follow the setting and use the stored threads."


@pytest.mark.asyncio
async def test_load_review_state_does_not_fail_the_review(monkeypatch):
    monkeypatch.setattr(
        review_processor,
        "build_review_state",
        AsyncMock(side_effect=RuntimeError("Conduit is down")),
    )

    review_state = await review_processor.load_review_state(
        MagicMock(), review_processor.StoredThreadData()
    )

    assert review_state is None, (
        "A failure to build the review state should be logged, not raised."
    )


def test_review_state_is_enabled_by_default():
    assert Settings.model_fields["review_state_enabled"].default, (
        "The review state should be built unless switched off."
    )


@pytest.mark.asyncio
async def test_load_review_state_skipped_when_disabled(monkeypatch):
    build_review_state = AsyncMock()
    monkeypatch.setattr(review_processor, "build_review_state", build_review_state)
    monkeypatch.setattr(settings, "review_state_enabled", False)

    review_state = await review_processor.load_review_state(
        MagicMock(), review_processor.StoredThreadData()
    )

    assert review_state is None, "No review state should be built when disabled."
    build_review_state.assert_not_awaited()


@pytest.mark.asyncio
async def test_load_stored_thread_data_skipped_when_disabled(monkeypatch):
    db = MagicMock(execute=AsyncMock())
    monkeypatch.setattr(settings, "review_state_enabled", False)
    review_request = ReviewRequest(platform=Platform.PHABRICATOR, revision_id=284711)

    stored_threads = await review_processor.load_stored_thread_data(db, review_request)

    assert stored_threads == review_processor.StoredThreadData(), (
        "Nothing should be loaded when disabled."
    )
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_load_thread_categories_returns_categories_per_comment():
    result = MagicMock()
    result.all.return_value = [(101, CommentCategory.SCOPE)]
    db = MagicMock(execute=AsyncMock(return_value=result))
    review_request = ReviewRequest(platform=Platform.PHABRICATOR, revision_id=284711)

    categories = await review_processor.load_thread_categories(db, review_request)

    assert categories == {101: CommentCategory.SCOPE}, (
        "`load_thread_categories` should return the category per Phabricator id."
    )
    query = str(db.execute.await_args.args[0])
    assert "review_requests.revision_id" in query, (
        "The categories should be limited to the request's revision."
    )


def test_build_generated_comment_marks_duplicates():
    posted = build_generated_comment(7, make_inline_comment())
    dropped = build_generated_comment(7, make_inline_comment(), duplicate_of=55)

    assert posted.disposition is CommentDisposition.POSTED, (
        "A comment without `duplicate_of` should be posted."
    )
    assert posted.duplicate_of_id is None, "A posted comment repeats no thread."
    assert dropped.disposition is CommentDisposition.DROPPED_DUPLICATE, (
        "A comment with `duplicate_of` should be dropped."
    )
    assert dropped.duplicate_of_id == 55, (
        "A dropped comment should record the thread it repeats."
    )


@pytest.mark.asyncio
async def test_submit_review_to_phabricator_skips_dropped_duplicates(monkeypatch):
    create_inline = AsyncMock(return_value=101)
    create_comment = AsyncMock()
    monkeypatch.setattr(review_processor, "create_inline_comment", create_inline)
    monkeypatch.setattr(review_processor, "create_revision_comment", create_comment)
    review_request = ReviewRequest(
        platform=Platform.PHABRICATOR, revision_id=284711, diff_id=1234567
    )
    review_request.is_first_published_review = AsyncMock(return_value=False)
    comments = make_generated_comments(CommentSeverity.MAJOR, CommentSeverity.CRITICAL)
    comments[1].disposition = CommentDisposition.DROPPED_DUPLICATE

    submitted = [
        comment
        async for comment, _ in review_processor.submit_review_to_platform(
            review_request, comments
        )
    ]

    assert submitted == [comments[0]], "A dropped duplicate should not be posted."
    message = create_comment.await_args.kwargs["message"]
    assert "critical" not in message, (
        "The findings summary should not count dropped duplicates."
    )


def test_dedup_gate_is_disabled_by_default():
    assert not Settings.model_fields["dedup_gate_enabled"].default, (
        "The de-duplication gate should stay off until switched on."
    )


@pytest.mark.asyncio
async def test_load_review_state_is_required_by_the_gate(monkeypatch):
    monkeypatch.setattr(
        review_processor,
        "build_review_state",
        AsyncMock(side_effect=RuntimeError("Conduit is down")),
    )
    monkeypatch.setattr(settings, "dedup_gate_enabled", True)

    with pytest.raises(RuntimeError, match="Conduit is down"):
        await review_processor.load_review_state(
            MagicMock(), review_processor.StoredThreadData()
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("dedup_gate_enabled", [True, False])
async def test_process_review_passes_review_state_to_the_gate(
    monkeypatch, dedup_gate_enabled
):
    patch = MagicMock(is_accessible=AsyncMock(return_value=True))
    patch.is_public.return_value = True
    monkeypatch.setattr(review_processor, "PhabricatorPatch", lambda **kwargs: patch)
    review_state = ReviewState(threads=(make_review_thread(),))
    monkeypatch.setattr(
        review_processor, "load_review_state", AsyncMock(return_value=review_state)
    )
    tool = MagicMock()
    tool.run = AsyncMock(
        return_value=CodeReviewToolResponse(
            review_comments=[make_inline_comment()],
            patch_summary="summary",
            general_comment="ok",
            details={},
            duplicate_comments=[
                DuplicateComment(comment=make_inline_comment(), duplicate_of=101)
            ],
        )
    )
    monkeypatch.setattr(review_processor, "get_code_review_tool", lambda: tool)
    monkeypatch.setattr(settings, "dedup_gate_enabled", dedup_gate_enabled)
    review_request = ReviewRequest(
        id=7, platform=Platform.PHABRICATOR, revision_id=284711, diff_id=1234567
    )

    comments, _, _, details = await review_processor.process_review(
        review_request, review_processor.StoredThreadData()
    )

    expected_review_state = review_state if dedup_gate_enabled else None
    assert tool.run.await_args.kwargs["review_state"] is expected_review_state, (
        "The review state should reach the tool only when the gate is enabled."
    )
    assert [comment.disposition for comment in comments] == [
        CommentDisposition.POSTED,
        CommentDisposition.DROPPED_DUPLICATE,
    ], "Dropped duplicates should be stored after the posted comments."
    assert details["review_state"]["threads"] == 1, (
        "The review state should be summarized in the details either way."
    )


@pytest.mark.parametrize("dedup_gate_enabled", [True, False])
def test_get_code_review_tool_creates_the_gate_only_when_enabled(
    monkeypatch, dedup_gate_enabled
):
    create = MagicMock()
    monkeypatch.setattr("bugbug.tools.code_review.CodeReviewTool.create", create)
    monkeypatch.setattr(settings, "dedup_gate_enabled", dedup_gate_enabled)

    review_processor.get_code_review_tool.__wrapped__()

    assert ("comment_deduplicator" not in create.call_args.kwargs) is (
        dedup_gate_enabled
    ), "The gate's tool should be created only when the gate is enabled."
