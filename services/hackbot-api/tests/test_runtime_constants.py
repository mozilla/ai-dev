"""The API and the runtime must agree on the values they share.

The runtime records actions and files. The API reads them later.
These tests make sure both use the same names.
"""

from app.action_handlers import email_handler
from app.action_handlers.registry import (
    HANDLERS,
    PATCH_ACTION_TYPES,
)
from app.routers import runs
from hackbot_runtime import changes
from hackbot_runtime.action_types import ActionType
from hackbot_runtime.actions import (
    email,
    github,
    phabricator,
)


def test_patch_action_types_match_runtime():
    assert PATCH_ACTION_TYPES == (
        phabricator.PATCH_ACTION_TYPES | github.PATCH_ACTION_TYPES
    )


def test_patch_artifact_matches_runtime():
    assert email_handler._PATCH_ARTIFACT == changes.PATCH_ARTIFACT
    assert runs._PATCH_ARTIFACT == changes.PATCH_ARTIFACT


def test_patch_placeholder_matches_runtime():
    assert email_handler.PATCH_PLACEHOLDER == email.PATCH_PLACEHOLDER


def test_action_types_match_handlers():
    runtime_action_types = {
        ActionType.AGENTS_START_RUN,
        ActionType.BUGZILLA_ADD_ATTACHMENT,
        ActionType.BUGZILLA_ADD_COMMENT,
        ActionType.BUGZILLA_CREATE_BUG,
        ActionType.BUGZILLA_UPDATE_BUG,
        ActionType.EMAIL_SEND,
        ActionType.FEEDBACK_REPORT_PROBLEM,
        ActionType.GITHUB_ADD_COMMENT,
        ActionType.GITHUB_ADD_INLINE_COMMENTS,
        ActionType.GITHUB_SUBMIT_PATCH,
        ActionType.PHABRICATOR_ADD_COMMENT,
        ActionType.PHABRICATOR_MARK_INLINE_COMMENT_DONE,
        ActionType.PHABRICATOR_SUBMIT_PATCH,
        ActionType.PHABRICATOR_UPDATE_PATCH,
        ActionType.PHABRICATOR_EDIT_REVISION,
        ActionType.REPO_BACKOUT,
        ActionType.SLACK_POST_MESSAGE,
        ActionType.TESTRAIL_SUBMIT_TEST_PLAN,
        ActionType.TRY_SERVER_PUSH,
    }

    assert runtime_action_types == HANDLERS.keys()
