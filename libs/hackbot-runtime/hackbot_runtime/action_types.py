from enum import StrEnum


class ActionType(StrEnum):
    BUGZILLA_UPDATE_BUG = "bugzilla.update_bug"  # ok
    BUGZILLA_ADD_COMMENT = "bugzilla.add_comment"
    BUGZILLA_ADD_ATTACHMENT = "bugzilla.add_attachment"  # ok test_claude_sdk as is
    BUGZILLA_CREATE_BUG = "bugzilla.create_bug"  # ok test_claude_sdk as is
    PHABRICATOR_SUBMIT_PATCH = "phabricator.submit_patch"  # ok
    PHABRICATOR_UPDATE_PATCH = "phabricator.update_patch"  # ok
    PHABRICATOR_ADD_COMMENT = "phabricator.add_comment"  # ok
    TESTRAIL_SUBMIT_TEST_PLAN = "testrail.submit_test_plan"  # OK test_actions_server_exposes_selected_testrail_tool as is
    SLACK_POST_MESSAGE = "slack.post_message"  # ok test_client, test_tools_are_exposed_under_the_slack_namespace stays as is
    EMAIL_SEND = (
        "email.send"  # ok, test_tools_are_exposed_under_the_email_namespace stays as is
    )
    TRY_SERVER_PUSH = "try_server.push"  # ok
    FEEDBACK_REPORT_PROBLEM = "feedback.report_problem"  # ok
    AGENTS_START_RUN = "agents.start_run"  # ok, test_start_run_is_exposed_under_the_agents_namespace stay as is
    GITHUB_ADD_COMMENT = "github.add_comment"
    GITHUB_ADD_INLINE_COMMENTS = "github.add_inline_comments"
    GITHUB_SUBMIT_PATCH = "github.submit_patch"
