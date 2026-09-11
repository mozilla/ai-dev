from hackbot_runtime.action_types import ActionType

# Tools that can modify the source repo — blocked under dry-run.
SOURCE_WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

# Bugzilla MCP tool names as exposed to the agent (mcp__<server>__<tool>).
BUGZILLA_READ_TOOLS = [
    "mcp__bugzilla__search_bugs",
    "mcp__bugzilla__get_bugs",
    "mcp__bugzilla__get_bug_comments",
    "mcp__bugzilla__get_bug_attachments",
    "mcp__bugzilla__download_attachment",
]

# Phabricator MCP tool names as exposed to the agent (mcp__<server>__<tool>).
PHABRICATOR_READ_TOOLS = [
    "mcp__phabricator__get_revision",
    "mcp__phabricator__get_revision_comments",
    "mcp__phabricator__get_revision_diff",
]

# Action types that the agent may record in any bug-fix workflow.
BUG_FIX_ACTIONS = [
    ActionType.BUGZILLA_UPDATE_BUG,
    ActionType.BUGZILLA_ADD_COMMENT,
    ActionType.BUGZILLA_ADD_ATTACHMENT,
    ActionType.BUGZILLA_CREATE_BUG,
    ActionType.TRY_SERVER_PUSH,
    ActionType.PHABRICATOR_SUBMIT_PATCH,
    ActionType.PHABRICATOR_UPDATE_PATCH,
    ActionType.PHABRICATOR_ADD_COMMENT,
    ActionType.PHABRICATOR_MARK_INLINE_COMMENT_DONE,
    ActionType.FEEDBACK_REPORT_PROBLEM,
]

# Firefox build/test tools.
FIREFOX_TOOLS = [
    "mcp__firefox__evaluate_testcase",
    "mcp__firefox__build_firefox",
    "mcp__firefox__evaluate_js_shell",
    "mcp__firefox__bootstrap_firefox",
]
