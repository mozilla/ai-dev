# Short tool names served by the broker (no mcp__bugzilla__ prefix).
BUGZILLA_BROKER_TOOLS = (
    "get_bugs",
    "get_bug_comments",
)

# Full tool names the agent is allowed to call (mcp__ prefix required by the SDK).
BUGZILLA_READ_TOOLS = [
    "mcp__bugzilla__get_bugs",
    "mcp__bugzilla__get_bug_comments",
]

MOZILLA_VCS_TOOLS = [
    "mcp__mozilla_vcs__get_commit_info",
    "mcp__mozilla_vcs__get_commit_diff",
]
