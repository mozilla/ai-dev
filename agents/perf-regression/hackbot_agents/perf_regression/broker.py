"""Serve the standard read-only Bugzilla tools from the credentialed sidecar."""

from contextlib import asynccontextmanager

import uvicorn
from agent_tools import bugzilla
from agent_tools.claude_sdk import build_sdk_server
from bugzilla_client import BugzillaClient
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.routing import Mount

TOOLS = [
    tool
    for tool in bugzilla.TOOLS
    if tool.name in {"get_bugs", "get_bug_comments", "get_bug_attachments"}
]


def build_app(client: BugzillaClient) -> Starlette:
    ctx = bugzilla.BugzillaContext(client=client)
    server = build_sdk_server("bugzilla", ctx, TOOLS)
    manager = StreamableHTTPSessionManager(app=server["instance"], stateless=True)

    @asynccontextmanager
    async def lifespan(app):
        async with client, manager.run():
            yield

    return Starlette(
        routes=[Mount("/mcp", app=manager.handle_request)], lifespan=lifespan
    )


def main() -> None:
    uvicorn.run(build_app(BugzillaClient()), host="0.0.0.0", port=8765)


if __name__ == "__main__":
    main()
