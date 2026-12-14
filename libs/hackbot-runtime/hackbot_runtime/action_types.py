from enum import StrEnum


class ActionType(StrEnum):
    BUGZILLA_UPDATE_BUG = "bugzilla.update_bug"
    BUGZILLA_ADD_COMMENT = "bugzilla.add_comment"
    BUGZILLA_ADD_ATTACHMENT = "bugzilla.add_attachment"
    BUGZILLA_CREATE_BUG = "bugzilla.create_bug"
    PHABRICATOR_SUBMIT_PATCH = "phabricator.submit_patch"
    PHABRICATOR_UPDATE_PATCH = "phabricator.update_patch"
    PHABRICATOR_ADD_COMMENT = "phabricator.add_comment"
    PHABRICATOR_MARK_INLINE_COMMENT_DONE = "phabricator.mark_inline_comment_done"
    PHABRICATOR_EDIT_REVISION = "phabricator.edit_revision"
    TESTRAIL_SUBMIT_TEST_PLAN = "testrail.submit_test_plan"
    SLACK_POST_MESSAGE = "slack.post_message"
    EMAIL_SEND = "email.send"
    TRY_SERVER_PUSH = "try_server.push"
    FEEDBACK_REPORT_PROBLEM = "feedback.report_problem"
    AGENTS_START_RUN = "agents.start_run"
    GITHUB_ADD_COMMENT = "github.add_comment"
    GITHUB_ADD_INLINE_COMMENTS = "github.add_inline_comments"
    GITHUB_SUBMIT_PATCH = "github.submit_patch"
    REPO_BACKOUT = "repo.backout"
