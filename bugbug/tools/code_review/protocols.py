from typing import Protocol

from bugbug.tools.code_review.data_types import DedupDecision, GeneratedReviewComment
from bugbug.tools.code_review.review_state import ReviewState
from bugbug.tools.core.platforms.base import Patch


class PatchSummarizer(Protocol):
    def run(self, patch: Patch) -> str: ...


class SuggestionFilterer(Protocol):
    def run(
        self, suggestions: list[GeneratedReviewComment]
    ) -> list[GeneratedReviewComment]: ...


class CommentDeduplicator(Protocol):
    async def run(
        self,
        candidates: list[GeneratedReviewComment],
        review_state: ReviewState,
    ) -> dict[int, DedupDecision]: ...
